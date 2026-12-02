# -*- coding: utf-8 -*-
"""每日复盘计划 — 完整吸收 stock_review 全部逻辑

编排流程:
  1. 指数行情 (sina批量)
  2. 市场宽度: 涨跌家数 (eastmoney HTTP API + Cookie)
  3. 涨跌停统计 (akshare)
  4. 概念资金流 Top10 (collectors/em_concept.py)
  5. 持仓股行情: 价格+PE/PB/市值/振幅+5日20日K线+公告/研报/新闻
  6. 自选股行情 (同持仓)
  7. 宏观快照: 美债/美联储/黄金/原油/汇率

用法:
    from plans.daily_report import run, format_report
    data = run(verbose=True)
    html = render(data, "review_report")
"""

import sys
import os
import json
import time
import re
import random
import requests
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import load_config
from collectors.ths_concept import fetch_ths_concept_fund_flow, fetch_ths_concept_by_change
from collectors.ths_mainforce import fetch_concept_flow_combined

# ── 全局请求会话 ──
SESSION = requests.Session()
from requests.adapters import HTTPAdapter
_adapter = HTTPAdapter(max_retries=3, pool_connections=10, pool_maxsize=10)
SESSION.mount("https://", _adapter)
SESSION.mount("http://", _adapter)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"

_LAST_REQUEST_TIME = 0

def _auto_sleep(min_gap=1.0):
    global _LAST_REQUEST_TIME
    now = time.time()
    elapsed = now - _LAST_REQUEST_TIME
    if elapsed < min_gap:
        time.sleep(min_gap - elapsed)
    _LAST_REQUEST_TIME = time.time()


def safe_request(url, timeout=10, headers=None, max_retries=2, rate_limit=True):
    """带防抖重试的 HTTP 请求"""
    if headers is None:
        headers = {"User-Agent": UA}
    for attempt in range(max_retries + 1):
        if attempt > 0:
            wait_sec = random.randint(15, 30)
            print(f"  ⚠️ 请求失败，等待 {wait_sec} 秒后重试 ({attempt}/{max_retries})...", file=sys.stderr)
            time.sleep(wait_sec)
        if rate_limit:
            _auto_sleep(0.8)
        try:
            r = SESSION.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200 or r.content:
                return r.content
        except Exception as e:
            continue
    return None


def eastmoney_headers():
    config = load_config()
    cookie = config.get('eastmoney', {}).get('cookie', '')
    return {"User-Agent": UA, "Referer": "https://quote.eastmoney.com/bk/", "Cookie": cookie}


# ── 股票代码前缀 ──

def get_sina_prefix(code):
    return "sh" if code.startswith("6") else "sz"


# ── 新浪行情 ──

def sina_fetch(codes):
    """批量新浪行情: codes=['sh000001','sz399001'] → {code: fields}"""
    code_list = ",".join(codes)
    url = f"https://hq.sinajs.cn/list={code_list}"
    raw = safe_request(url, timeout=10, headers={"Referer": "https://finance.sina.com.cn"}, rate_limit=False)
    if not raw:
        return {}
    try:
        text = raw.decode("gbk")
    except:
        text = raw.decode("utf-8", errors="replace")
    results = {}
    for line in text.strip().split("\n"):
        if "=" not in line or '"' not in line:
            continue
        var = line.split("=")[0]
        code = var.split("_")[-1]
        content = line.split('"')[1]
        if content:
            results[code] = content.split(",")
    return results


# ── 腾讯详情 (PE/PB/市值/振幅/量比) ──

def tencent_detail(code):
    prefix = get_sina_prefix(code)
    url = f"https://qt.gtimg.cn/q={prefix}{code}"
    raw = safe_request(url, timeout=6, rate_limit=False)
    if not raw:
        return {}
    try:
        text = raw.decode("gbk")
    except:
        text = raw.decode("utf-8", errors="replace")
    if "~" not in text:
        return {}
    parts = text.split("~")
    if len(parts) < 50:
        return {}
    return {
        "name": parts[1],
        "code": parts[2],
        "price": float(parts[3]) if parts[3] else 0,
        "prev_close": float(parts[4]) if parts[4] else 0,
        "open": float(parts[5]) if parts[5] else 0,
        "volume": float(parts[36]) if len(parts) > 36 and parts[36] else 0,
        "amount": float(parts[35].split("/")[2]) if len(parts) > 35 and "/" in parts[35] else 0,
        "pe": float(parts[52]) if len(parts) > 52 and parts[52] else None,
        "pb": float(parts[46]) if len(parts) > 46 and parts[46] else None,
        "total_mv": float(parts[45]) if len(parts) > 45 and parts[45] else None,
        "float_mv": float(parts[44]) if len(parts) > 44 and parts[44] else None,
        "amplitude": float(parts[43]) if len(parts) > 43 and parts[43] else 0,
        "volume_ratio": float(parts[49]) if len(parts) > 49 and parts[49] else 0,
        "change": float(parts[31]) if len(parts) > 31 and parts[31] else 0,
        "change_pct": float(parts[32]) if len(parts) > 32 and parts[32] else 0,
        "high": float(parts[33]) if len(parts) > 33 and parts[33] else 0,
        "low": float(parts[34]) if len(parts) > 34 and parts[34] else 0,
    }


# ── 腾讯K线 ──

def tencent_kline(code, days=30):
    """K线 (主源腾讯qfq, 备源新浪)

    返回: [[date, open, close, high, low, volume], ...]
    ⚠ 备源生效时为新浪K线, 【无成交额字段且不复权】——本函数的下游
    (calc_multi_day_change/calc_technical_indicators) 只吃close/volume, 安全;
    新增调用方若需要成交额严禁走本函数 (详见
    industry_screener.sina_kline_fallback 文档)。
    """
    prefix = get_sina_prefix(code)
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},day,,,{days},qfq"
    raw = safe_request(url, timeout=6, rate_limit=False)
    klines = []
    if raw:
        try:
            data = json.loads(raw)
            stock_data = data.get("data", {}).get(f"{prefix}{code}", {})
            klines = stock_data.get("qfqday", stock_data.get("day", []))
            if not klines:
                for k, v in stock_data.items():
                    if isinstance(v, list) and len(v) > 0:
                        klines = v
                        break
        except Exception:
            klines = []  # WAF拦截时返回HTML, 解析失败走备源
    if not klines:
        from plans.industry_screener import sina_kline_fallback
        klines = sina_kline_fallback(f"{prefix}{code}", days)
    return klines


def _fetch_index_kline(code, days=60):
    """获取指数K线数据 (新浪API)
    
    code格式: sh000001, sz399001 等
    返回: [[date, open, close, high, low, volume], ...]
    """
    url = (
        f"https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_data=/CN_MarketDataService.getKLineData"
        f"?symbol={code}&scale=240&ma=no&datalen={days}"
    )
    raw = safe_request(url, timeout=6, rate_limit=False)
    if not raw:
        return []
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8', errors='ignore')
    try:
        # 解析jsonp: 可能前缀有 /*...*/ 注释，找到 var _data=( 的位置
        start = raw.index('(') + 1
        end = raw.rindex(')')
        json_str = raw[start:end]
        data = json.loads(json_str)
    except:
        return []
    if not data:
        return []  # datalen过大(如2000)时新浪返回null, 实测1000可用
    # 转换为 calc_technical_indicators 期望的格式: [date, open, close, high, low, volume]
    klines = []
    for item in data:
        klines.append([
            item.get('day', ''),
            float(item.get('open', 0)),
            float(item.get('close', 0)),
            float(item.get('high', 0)),
            float(item.get('low', 0)),
            float(item.get('volume', 0)),
        ])
    return klines


def calc_multi_day_change(klines):
    """计算多日涨跌幅"""
    if not klines or len(klines) < 5:
        return {}
    closes = [float(k[2]) for k in klines]
    result = {}
    if len(closes) >= 5:
        result["chg_5d"] = round((closes[-1] - closes[-5]) / closes[-5] * 100, 2)
    if len(closes) >= 10:
        result["chg_10d"] = round((closes[-1] - closes[-10]) / closes[-10] * 100, 2)
    if len(closes) >= 20:
        result["chg_20d"] = round((closes[-1] - closes[-20]) / closes[-20] * 100, 2)
    return result


# ── 公告/研报/新闻 ──

def fetch_announcements(code, max_items=3):
    url = f"https://np-anotice-stock.eastmoney.com/api/security/ann?page_size={max_items}&page_index=1&ann_type=A&stock_list={code}"
    raw = safe_request(url, timeout=6, headers={
        "User-Agent": UA, "Referer": "https://data.eastmoney.com/"
    })
    if not raw:
        return []
    try:
        data = json.loads(raw)
        items = data.get("data", {}).get("list", [])
        result = []
        for item in items[:max_items]:
            title = item.get("title", "")
            if ":" in title:
                title = title.split(":", 1)[1]
            date = item.get("notice_date", "")[:10] if item.get("notice_date") else ""
            # art_code: 东财公告PDF定位码(2026-10-30实测验证 H2_{art_code}_1.pdf 可下载), S4正文抓取用
            result.append({"title": title, "date": date, "art_code": item.get("art_code")})
        return result
    except:
        return []


def fetch_research_reports(code, max_items=3):
    url = f"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_WEB_RESEARCHREPORTDETAIL&columns=ALL&filter=(SECURITY_CODE%3D%22{code}%22)&pageNumber=1&pageSize={max_items}&sortColumns=REPORT_DATE&sortTypes=-1&source=WEB&client=WEB"
    raw = safe_request(url, timeout=6, headers={
        "User-Agent": UA, "Referer": "https://data.eastmoney.com/"
    })
    if not raw:
        return []
    try:
        data = json.loads(raw)
        items = data.get("result", {}).get("data", [])
        if not items:
            return []
        result = []
        for item in items[:max_items]:
            result.append({
                "title": item.get("TITLE", "")[:60],
                "date": item.get("REPORT_DATE", "")[:10],
                "org": item.get("ORG_NAME", ""),
                "rating": item.get("RATING_NAME", ""),
            })
        return result
    except:
        return []


def fetch_stock_news(name, max_items=3):
    import urllib.parse
    param_str = json.dumps({
        "uid": "", "keyword": name, "type": ["cmsArticleWebOld"],
        "client": "web", "clientType": "web", "clientVersion": "curr",
        "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default",
            "pageIndex": 1, "pageSize": max_items, "preTag": "", "postTag": ""}}
    })
    url = f"https://search-api-web.eastmoney.com/search/jsonp?cb=jQuery&param={urllib.parse.quote(param_str)}"
    raw = safe_request(url, timeout=8, headers={
        "User-Agent": UA, "Referer": "https://so.eastmoney.com/",
    })
    if not raw:
        return []
    try:
        text = raw.decode("utf-8", errors="replace")
        start = text.find("({")
        end = text.rfind("})")
        if start >= 0 and end > start:
            text = text[start+1:end+1]
        data = json.loads(text)
        items = data.get("result", {}).get("cmsArticleWebOld", [])
        result = []
        for item in items[:max_items]:
            title = re.sub(r"</?em>", "", item.get("title", ""))
            result.append({"title": title[:80], "date": item.get("date", "")[:10],
                "media": item.get("mediaName", ""), "url": item.get("url", "")})
        return result
    except:
        return []


# ── 涨跌家数 ──

def fetch_market_breadth():
    """涨跌家数+涨跌停。委托 collectors.breadth:
    家数=新浪全量翻页优先(2026-09-30与同花顺APP对照验证一致), 东财push2兜底(口径存疑);
    涨跌停=akshare涨停池(更精确, 覆盖家数结果中push2的limit字段)。"""
    from collectors.breadth import fetch_breadth, fetch_limit_stats

    result = fetch_breadth()
    # 涨跌停统一用 akshare 涨停池(新浪/东财家数源都不带或不准)
    limits = fetch_limit_stats()
    result["limit_up"] = limits.get("zt_count", result.get("limit_up", 0))
    result["limit_down"] = limits.get("dt_count", result.get("limit_down", 0))
    # 最高连板数(情绪周期定位用, 涨停池全量遍历已含 lianban 字段)
    try:
        result["max_lianban"] = max((z.get("lianban", 1) for z in limits.get("zt_stocks", [])), default=None)
    except Exception:
        result["max_lianban"] = None
    return result


# ── 宏观数据 ──

def fetch_fred_data():
    """从 FRED API 获取美国宏观数据"""
    result = {}
    for sid, name in [("DGS10", "us_10y_treasury"), ("FEDFUNDS", "fed_funds_rate")]:
        url = f"https://api.stlouisfed.org/fred/series/observations?series_id={sid}&api_key=fd274b774f3863bfac60cc5a41227e63&file_type=json&sort_order=desc&limit=1"
        raw = safe_request(url, timeout=8, rate_limit=False)
        if raw:
            try:
                data = json.loads(raw)
                obs = data.get("observations", [])
                if obs:
                    result[name] = {"value": float(obs[0]["value"]), "date": obs[0]["date"]}
            except:
                pass
    return result


def fetch_commodities():
    """从新浪获取黄金、白银、原油价格"""
    raw = sina_fetch(["hf_GC", "hf_SI", "hf_CL"])
    result = {}
    for key, name in [("GC", "gold"), ("SI", "silver"), ("CL", "crude")]:
        row = raw.get(key)
        if row and len(row) > 3:
            price = float(row[0]) if row[0] else 0
            prev_close = float(row[2]) if len(row) > 2 and row[2] else price
            change_pct = round((price - prev_close) / prev_close * 100, 2) if prev_close else 0
            result[name] = {"price": price, "change_pct": change_pct,
                "name": row[13] if len(row) > 13 else ""}
    return result


# ── 个股详情 (含K线+公告+研报+新闻) ──

def calc_technical_indicators(klines):
    """基于K线数据计算短线技术指标
    
    K线格式: [date, open, close, high, low, volume]
    返回包含所有短线指标的dict
    """
    if not klines or len(klines) < 20:
        return {}
    
    closes = [float(k[2]) for k in klines]
    highs = [float(k[3]) for k in klines]
    lows = [float(k[4]) for k in klines]
    volumes = [float(k[5]) for k in klines]
    n = len(closes)
    result = {}
    
    # ── 1. 均线 MA5/MA10/MA20 ──
    ma5 = sum(closes[-5:]) / 5
    ma10 = sum(closes[-10:]) / 10
    ma20 = sum(closes[-20:]) / 20
    cur = closes[-1]
    
    if ma5 > ma10 > ma20:
        ma_arr = "多头排列"
    elif ma5 < ma10 < ma20:
        ma_arr = "空头排列"
    elif cur > ma5 > ma10:
        ma_arr = "向上发散"
    elif cur < ma5 < ma10:
        ma_arr = "向下发散"
    else:
        ma_arr = "交叉缠绕"
    
    result['ma'] = {
        'ma5': round(ma5, 2),
        'ma10': round(ma10, 2),
        'ma20': round(ma20, 2),
        'arrangement': ma_arr,
    }
    
    # ── 2. KDJ (9,3,3) ──
    period = 9
    rsv_list = []
    for i in range(period - 1, n):
        h9 = max(highs[i-period+1:i+1])
        l9 = min(lows[i-period+1:i+1])
        rsv = (closes[i] - l9) / (h9 - l9) * 100 if h9 != l9 else 50.0
        rsv_list.append(rsv)
    
    k_val = d_val = 50.0
    for rsv in rsv_list:
        k_val = 2.0/3.0 * k_val + 1.0/3.0 * rsv
        d_val = 2.0/3.0 * d_val + 1.0/3.0 * k_val
    j_val = 3 * k_val - 2 * d_val
    
    k_prev = d_prev = 50.0
    for rsv in rsv_list[:-1]:
        k_prev = 2.0/3.0 * k_prev + 1.0/3.0 * rsv
        d_prev = 2.0/3.0 * d_prev + 1.0/3.0 * k_prev
    
    kdj_cross = ""
    if k_val > d_val and k_prev <= d_prev:
        kdj_cross = "金叉"
    elif k_val < d_val and k_prev >= d_prev:
        kdj_cross = "死叉"
    
    if j_val > 100:
        kdj_zone = "超买"
    elif j_val < 0:
        kdj_zone = "超卖"
    elif k_val > 80:
        kdj_zone = "高位"
    elif k_val < 20:
        kdj_zone = "低位"
    else:
        kdj_zone = "中性"
    
    result['kdj'] = {
        'k': round(k_val, 1),
        'd': round(d_val, 1),
        'j': round(j_val, 1),
        'cross': kdj_cross,
        'zone': kdj_zone,
    }
    
    # ── 3. RSI (6日) ──
    gains, losses = [], []
    for i in range(-6, 0):
        diff = closes[i] - closes[i-1]
        gains.append(diff if diff > 0 else 0)
        losses.append(-diff if diff < 0 else 0)
    avg_gain = sum(gains) / 6
    avg_loss = sum(losses) / 6
    if avg_loss == 0:
        rsi6 = 100.0
    else:
        rsi6 = 100 - 100 / (1 + avg_gain / avg_loss)
    
    if rsi6 > 80:
        rsi_zone = "超买"
    elif rsi6 > 60:
        rsi_zone = "偏强"
    elif rsi6 > 40:
        rsi_zone = "中性"
    elif rsi6 > 20:
        rsi_zone = "偏弱"
    else:
        rsi_zone = "超卖"
    
    result['rsi'] = {'rsi6': round(rsi6, 1), 'zone': rsi_zone}
    
    # ── 4. MACD (12,26,9) ──
    e12 = e26 = closes[0]
    dif_list = []
    for c in closes:
        e12 = c * 2.0/13.0 + e12 * 11.0/13.0
        e26 = c * 2.0/27.0 + e26 * 25.0/27.0
        dif_list.append(e12 - e26)
    
    dea_v = dif_list[0]
    dea_list = []
    for d in dif_list:
        dea_v = d * 2.0/10.0 + dea_v * 8.0/10.0
        dea_list.append(dea_v)
    
    dif = dif_list[-1]
    dea = dea_list[-1]
    bar = 2 * (dif - dea)
    bar_prev = 2 * (dif_list[-2] - dea_list[-2])
    
    macd_cross = ""
    if dif > dea and dif_list[-2] <= dea_list[-2]:
        macd_cross = "金叉"
    elif dif < dea and dif_list[-2] >= dea_list[-2]:
        macd_cross = "死叉"
    
    if bar > 0 and bar > bar_prev:
        trend = "红柱放大"
    elif bar > 0:
        trend = "红柱缩短"
    elif bar < bar_prev:
        trend = "绿柱放大"
    else:
        trend = "绿柱缩短"
    
    result['macd'] = {
        'dif': round(dif, 3),
        'dea': round(dea, 3),
        'bar': round(bar, 3),
        'cross': macd_cross,
        'trend': trend,
    }
    
    # ── 5. 量价关系 ──
    vol_5 = sum(volumes[-5:]) / 5
    vr = volumes[-1] / vol_5 if vol_5 > 0 else 1
    chg = closes[-1] - closes[-2]
    
    if vr > 1.5 and chg > 0:
        vp = "放量上涨"
    elif vr > 1.5 and chg < 0:
        vp = "放量下跌"
    elif vr < 0.7 and chg > 0:
        vp = "缩量上涨"
    elif vr < 0.7 and chg < 0:
        vp = "缩量下跌"
    else:
        vp = "量价平稳"
    
    result['vol_price'] = {'ratio': round(vr, 2), 'desc': vp}
    
    # ── 6. 连涨跌天数 ──
    streak = 0
    for i in range(n-1, 0, -1):
        if closes[i] > closes[i-1]:
            if streak >= 0:
                streak += 1
            else:
                break
        elif closes[i] < closes[i-1]:
            if streak <= 0:
                streak -= 1
            else:
                break
        else:
            break
    
    if streak > 0:
        result['streak'] = str(streak) + "日涨"
    elif streak < 0:
        result['streak'] = str(abs(streak)) + "日跌"
    else:
        result['streak'] = "平盘"
    
    # ── 7. 支撑/压力位 ──
    recent_lows = sorted(lows[-10:])[:3]
    recent_highs = sorted(highs[-10:], reverse=True)[:3]
    result['levels'] = {
        'support': round(sum(recent_lows)/3, 2),
        'resistance': round(sum(recent_highs)/3, 2),
    }
    
    # ── 8. 反转信号检测 ──
    reversal_signals = []
    reversal_score = 0
    kdj = result['kdj']
    rsi = result['rsi']
    
    # 底部反转信号
    # 1. 超卖共振：KDJ J<0 + RSI<20 + 连跌≥3日
    if kdj.get('j', 50) < 0 and rsi.get('rsi6', 50) < 20 and streak <= -3:
        reversal_signals.append("🔥 底部反转：超卖共振（KDJ+RSI+连跌）")
        reversal_score += 30
    
    # 2. KDJ低位金叉 + 量价配合（缩量下跌后放量上涨）
    if result['kdj']['cross'] == '金叉' and kdj.get('k', 50) < 30:
        # 检查是否从缩量下跌转为放量上涨
        if n >= 2 and volumes[-1] > volumes[-2] * 1.3 and closes[-1] > closes[-2]:
            reversal_signals.append("🔥 底部反转：KDJ低位金叉+放量反弹")
            reversal_score += 25
    
    # 3. MACD绿柱缩短 + 站上MA5
    if result['macd']['trend'] == '绿柱缩短' and cur > ma5:
        reversal_signals.append("🟢 企稳信号：MACD绿柱缩短+站上MA5")
        reversal_score += 20
    
    # 顶部反转信号
    # 1. 超买共振：KDJ J>100 + RSI>80 + 连涨≥3日
    if kdj.get('j', 50) > 100 and rsi.get('rsi6', 50) > 80 and streak >= 3:
        reversal_signals.append("⚠️ 顶部反转：超买共振（KDJ+RSI+连涨）")
        reversal_score -= 30
    
    # 2. KDJ高位死叉 + 放量滞涨
    if result['kdj']['cross'] == '死叉' and kdj.get('k', 50) > 70:
        price_chg_pct = (closes[-1] - closes[-2]) / closes[-2] * 100 if closes[-2] > 0 else 0
        if vr > 1.3 and price_chg_pct < 1.0:
            reversal_signals.append("⚠️ 顶部反转：KDJ高位死叉+放量滞涨")
            reversal_score -= 25
    
    # 3. MACD红柱缩短 + 跌破MA5
    if result['macd']['trend'] == '红柱缩短' and cur < ma5:
        reversal_signals.append("🔴 转弱信号：MACD红柱缩短+跌破MA5")
        reversal_score -= 20
    
    result['reversal'] = {
        'signals': reversal_signals,
        'score': reversal_score,
    }
    
    # ── 9. 综合评分 ──
    score = 0
    signals = []
    
    if result['kdj']['cross'] == '金叉':
        score += 25
        signals.append("KDJ金叉→短线买入信号")
    elif result['kdj']['cross'] == '死叉':
        score -= 25
        signals.append("KDJ死叉→短线卖出信号")
    
    if result['kdj']['zone'] == '超卖':
        score += 15
        signals.append("KDJ超卖区→关注反弹")
    elif result['kdj']['zone'] == '超买':
        score -= 15
        signals.append("KDJ超买区→注意回调")
    
    if result['rsi']['zone'] == '超卖':
        score += 15
        signals.append("RSI超卖→可能反弹")
    elif result['rsi']['zone'] == '超买':
        score -= 15
        signals.append("RSI超买→注意风险")
    
    if result['macd']['cross'] == '金叉':
        score += 20
        signals.append("MACD金叉→趋势转多")
    elif result['macd']['cross'] == '死叉':
        score -= 20
        signals.append("MACD死叉→趋势转空")
    
    if result['macd']['trend'] == '红柱放大':
        score += 10
    elif result['macd']['trend'] == '绿柱放大':
        score -= 10
    
    if ma_arr == '多头排列':
        score += 15
        signals.append("均线多头排列→趋势向上")
    elif ma_arr == '空头排列':
        score -= 15
        signals.append("均线空头排列→趋势向下")
    
    if vp == '放量上涨':
        score += 10
        signals.append("放量上涨→多方强势")
    elif vp == '放量下跌':
        score -= 10
        signals.append("放量下跌→空方强势")
    elif vp == '缩量上涨':
        score -= 5
        signals.append("缩量上涨→上涨乏力")
    
    if streak >= 4:
        signals.append("已" + str(streak) + "连涨→获利了结压力")
        score -= 10
    elif streak <= -4:
        signals.append("已" + str(abs(streak)) + "连跌→关注超跌反弹")
        score += 10
    
    # 加入反转分数
    score += reversal_score
    for rs in reversal_signals:
        signals.append(rs)
    
    score = max(-100, min(100, score))
    
    if score >= 40:
        advice = "🟢 短线偏多，可持仓或加仓"
    elif score >= 15:
        advice = "🟢 短线偏多，谨慎持有"
    elif score <= -40:
        advice = "🔴 短线偏空，建议减仓或离场"
    elif score <= -15:
        advice = "🔴 短线偏空，注意控制仓位"
    else:
        advice = "⚪ 短线中性，观望为主"
    
    result['short_term'] = {
        'score': score,
        'signals': signals,
        'advice': advice,
    }
    
    return result


def fetch_single_stock(s, sina_data=None, max_info=3):
    """获取单只持仓的完整数据。max_info: 公告/研报/新闻条数(持仓8条供S4初筛, 自选保持3条)"""
    code = s["code"]
    stock = {"code": code, "name": s.get("name", ""), "note": s.get("note", ""),
             "cost": s.get("cost", 0), "shares": s.get("shares", 0)}
    if s.get("thesis"):
        stock["thesis"] = s["thesis"]   # S4 thesis判定输入(模板不直接展示, 底部档案从config读)

    # 腾讯详情
    detail = tencent_detail(code)
    if detail:
        stock.update({
            "name": stock["name"] or detail.get("name", ""),
            "price": detail.get("price", 0),
            "prev_close": detail.get("prev_close", 0),
            "open": detail.get("open", 0),
            "high": detail.get("high", 0),
            "low": detail.get("low", 0),
            "volume": detail.get("volume", 0),
            "amount": detail.get("amount", 0),
            "pe": detail.get("pe"),
            "pb": detail.get("pb"),
            "total_mv": detail.get("total_mv"),
            "float_mv": detail.get("float_mv"),
            "amplitude": detail.get("amplitude"),
            "volume_ratio": detail.get("volume_ratio"),
            "change": detail.get("change", 0),
            "change_pct": detail.get("change_pct", 0),
        })

    # 新浪日期/时间
    if sina_data:
        prefix = get_sina_prefix(code)
        row = sina_data.get(f"{prefix}{code}")
        if row and len(row) > 30:
            stock["date"] = row[30]
            stock["time"] = row[31]

    # K线 → 5日/20日涨跌 + 短线指标
    klines = tencent_kline(code, days=30)
    if klines and len(klines) >= 5:
        stock.update(calc_multi_day_change(klines))
        # 计算短线技术指标
        indicators = calc_technical_indicators(klines)
        if indicators:
            stock['technical_indicators'] = indicators

    # 公告/研报/新闻
    stock["announcements"] = fetch_announcements(code, max_items=max_info)
    stock["research_reports"] = fetch_research_reports(code, max_items=max_info)
    stock["news"] = fetch_stock_news(s.get("name", code), max_items=max_info)

    time.sleep(0.15)
    return stock


# ── 配置加载 ──

def _get_portfolio() -> list:
    """从 config.yaml 读取持仓列表"""
    config = load_config()
    return config.get('portfolio', [])


def _get_indices() -> list:
    config = load_config()
    return config.get('indices', [
        {'code': 'sh000001', 'name': '上证指数'},
        {'code': 'sz399001', 'name': '深证成指'},
        {'code': 'sz399006', 'name': '创业板指'},
    ])


def _get_watchlist() -> list:
    wl_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'watchlist.json')
    if os.path.exists(wl_path):
        with open(wl_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


# ── 主流程 ──

def run(date=None, verbose=True):
    """执行每日复盘"""
    if not date:
        date = datetime.now().strftime("%Y%m%d")

    result = {'date': date, 'fetch_time': datetime.now().strftime("%Y-%m-%d %H:%M")}

    config = load_config()

    # 1. 指数行情 (新浪)
    if verbose:
        print("📊 采集指数行情...", file=sys.stderr)
    indices_cfg = _get_indices()
    index_codes = [i['code'] for i in indices_cfg]
    index_names = {i['code']: i['name'] for i in indices_cfg}
    index_raw = sina_fetch(index_codes)

    indices = []
    total_amount = 0
    for idx in indices_cfg:
        code = idx['code']
        row = index_raw.get(code)
        info = {"name": index_names.get(code, code), "code": code}
        if row and len(row) > 30:
            info["price"] = float(row[3])
            info["prev_close"] = float(row[2])
            info["open"] = float(row[1])
            info["high"] = float(row[4])
            info["low"] = float(row[5])
            info["amount"] = float(row[9])
            info["date"] = row[30]
            info["time"] = row[31]
            info["change"] = round(info["price"] - info["prev_close"], 2)
            info["change_pct"] = round(
                (info["price"] - info["prev_close"]) / info["prev_close"] * 100, 2
            )
            if code in ("sh000001", "sz399001"):
                total_amount += info["amount"]
        indices.append(info)
    result['indices'] = indices

    # 1b. 指数短线技术指标
    if verbose:
        print("📐 计算指数短线指标...", file=sys.stderr)
    for idx_info in indices:
        code = idx_info['code']
        klines = _fetch_index_kline(code, days=60)
        if klines and len(klines) >= 20:
            ti = calc_technical_indicators(klines)
            if ti:
                idx_info['technical_indicators'] = ti

    # 2. 市场宽度
    if verbose:
        print("📈 采集涨跌家数...", file=sys.stderr)
    try:
        result['breadth'] = fetch_market_breadth()
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 涨跌家数异常: {e}", file=sys.stderr)
        result['breadth'] = {"up": 0, "down": 0, "flat": 0, "limit_up": 0, "limit_down": 0}

    # 3. 概念资金流 Top10 + 涨幅 Top10 (同花顺)
    # 主力净流入榜: 超大单+大单口径(与同花顺APP一致), 附全口径主动净额识别派发/吸筹背离
    if verbose:
        print("💰 采集概念主力资金流...", file=sys.stderr)
    try:
        concepts_fund = fetch_concept_flow_combined(top_n=10)
        result['concepts_fund'] = concepts_fund
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 概念主力资金流异常: {e}, 降级全口径gnzjl前50", file=sys.stderr)
        try:
            concepts_fund = fetch_ths_concept_fund_flow(top_n=10)
            for c in concepts_fund:
                c['active_net'] = None  # 降级路径无主力数据, 模板显示"—"
                c['diverge'] = ''
            result['concepts_fund'] = concepts_fund
            result['concepts_fund_fallback'] = True
        except Exception as e2:
            if verbose:
                print(f"  ⚠️ 概念资金流降级也失败: {e2}", file=sys.stderr)
            result['concepts_fund'] = []
    
    if verbose:
        print("📈 采集概念涨幅榜...", file=sys.stderr)
    try:
        # 涨幅榜复用主力合并数据(同一数据源, 主力/主动两口径齐全), 全量按涨幅取前10
        concepts_change_all = fetch_concept_flow_combined(top_n=None, verbose=False)
        concepts_change = sorted(concepts_change_all, key=lambda x: x['change_pct'], reverse=True)[:10]
        result['concepts_change'] = concepts_change
        # S6/F5: 领跌板块Bottom5(极端行情专区结构拆解用, 同一数据源零额外请求)
        result['concepts_decline'] = sorted(concepts_change_all, key=lambda x: x['change_pct'])[:5]
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 概念涨幅榜异常: {e}", file=sys.stderr)
        try:
            concepts_change = fetch_ths_concept_by_change(top_n=10)
            for c in concepts_change:
                c['active_net'] = c.get('net')  # 降级路径net为全口径
                c['diverge'] = ''
            result['concepts_change'] = concepts_change
            result['concepts_decline'] = []     # 降级路径无领跌榜, S6结构拆解容忍缺失
        except Exception:
            result['concepts_change'] = []

    time.sleep(0.5)

    # 4. 宏观数据
    if verbose:
        print("🌍 采集宏观数据...", file=sys.stderr)
    usd_cny = None
    forex_raw = sina_fetch(["fx_susdcnh", "USDCNY"])
    for key in ["susdcnh", "USDCNY"]:
        if forex_raw.get(key) and len(forex_raw[key]) > 3:
            usd_cny = float(forex_raw[key][3])
            break

    fred = fetch_fred_data()
    commodities = fetch_commodities()
    result['macro'] = {
        "us_treasury_10y": fred.get("us_10y_treasury", {}).get("value"),
        "us_treasury_10y_date": fred.get("us_10y_treasury", {}).get("date"),
        "fed_rate": fred.get("fed_funds_rate", {}).get("value"),
        "fed_rate_date": fred.get("fed_funds_rate", {}).get("date"),
        "usd_cny": usd_cny,
        "total_market_amount": round(total_amount / 1e8, 2),
        "gold": commodities.get("gold"),
        "silver": commodities.get("silver"),
        "crude": commodities.get("crude"),
    }

    # 5. 持仓个股 (完整数据)
    if verbose:
        print("💼 采集持仓行情...", file=sys.stderr)
    portfolio = _get_portfolio()
    if portfolio:
        pf_codes = [f"{get_sina_prefix(p['code'])}{p['code']}" for p in portfolio]
        sina_all = sina_fetch(pf_codes)
        result['portfolio'] = []
        for p in portfolio:
            stock = fetch_single_stock(p, sina_all, max_info=8)   # S4: 持仓信息条目3→8供初筛
            result['portfolio'].append(stock)
    else:
        result['portfolio'] = []

    # 6. 自选股行情
    if verbose:
        print("👀 采集自选股行情...", file=sys.stderr)
    watchlist = _get_watchlist()
    if watchlist:
        wl_codes = [f"{get_sina_prefix(w['code'])}{w['code']}" if isinstance(w, dict) else f"{get_sina_prefix(w)}{w}" for w in watchlist]
        wl_raw = sina_fetch(wl_codes)
        result['watchlist'] = []
        for w in watchlist:
            if isinstance(w, dict):
                code = w['code']
                name = w.get('name', code)
            else:
                code = w
                name = code
            stock = fetch_single_stock({"code": code, "name": name, "note": ""}, wl_raw)
            result['watchlist'].append(stock)
    else:
        result['watchlist'] = []

    if verbose:
        print("✅ 每日复盘完成", file=sys.stderr)

    # 7b. 情绪周期定位+近20日时序SVG (S3/F3, 规则引擎; 失败自动降级不影响报告)
    try:
        from analysis.sentiment_cycle import attach_sentiment_cycle
        attach_sentiment_cycle(result)
        if verbose and result.get("sentiment_cycle", {}).get("phase"):
            sc = result["sentiment_cycle"]
            print(f"🎭 情绪周期: {sc['phase']} (热度{sc['score']}/100)", file=sys.stderr)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 情绪周期计算失败(不影响报告): {e}", file=sys.stderr)

    # 7c. LLM解读流水线 (S4/F1+F2: thesis判定+信息分级解读; 失败自动降级纯标题, 不影响报告)
    try:
        from analysis.llm_interpret import attach_interpretations
        if verbose:
            print("🧠 LLM解读持仓信息(thesis判定+分级)...", file=sys.stderr)
        attach_interpretations(result, verbose=verbose)
    except Exception as e:
        result['llm_interpret_degraded'] = True
        if verbose:
            print(f"  ⚠️ LLM解读失败(降级纯标题): {e}", file=sys.stderr)

    # 7d. 昨日研判验证 + 今日断言生成 (S5/F4; 失败自动降级, 不影响报告)
    try:
        from analysis.verify_guidance import verify_previous, generate_assertions
        if verbose:
            print("✅ 昨日研判验证…", file=sys.stderr)
        verify_previous(result, verbose=verbose)
        generate_assertions(result, verbose=verbose)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 研判验证失败(不影响报告): {e}", file=sys.stderr)

    # 7e. 极端行情专区 (S6/F5; 未触发时只挂占位; 失败自动降级, 不影响报告)
    try:
        from analysis.extreme_mode import attach_extreme
        attach_extreme(result, verbose=verbose)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 极端行情模块失败(不影响报告): {e}", file=sys.stderr)

    # 7f. 新机会扫描 (OPPORTUNITY_SCAN_DESIGN.md; 新进TOP50+点火首放低位, LLM短期信号×长期价值判定; 失败降级不阻塞)
    try:
        from analysis.opportunity_scan import attach_opportunity
        attach_opportunity(result, verbose=verbose)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 机会扫描模块失败(不影响报告): {e}", file=sys.stderr)
        result['opportunity_degraded'] = True

    # 7g. 市场温度计·状态切换检测 (MARKET_REGIME_DESIGN.md §五; 纯规则零token; 失败降级不阻塞)
    try:
        from analysis.market_regime import attach_regime
        attach_regime(result, verbose=verbose)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 市场温度计模块失败(不影响报告): {e}", file=sys.stderr)
        result['market_regime'] = {'date': result.get('date'), 'quiet': True, 'degraded': str(e),
                                   'playbook': None, 'playbook_text': '', 'signals': [], 'n_families': 0}

    # 7h. 名单事件监控 (INDEX_EVENTS_DESIGN.md; 指数调样/港股通/风险警示, 纯规则零token; 失败降级不阻塞)
    try:
        from analysis.index_events import attach_index_events
        attach_index_events(result, verbose=verbose)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 名单事件模块失败(不影响报告): {e}", file=sys.stderr)
        result['index_events'] = {'date': result.get('date'), 'events': [], 'degraded': str(e)}

    # 8. 复盘数据落盘 (cache/review_history/YYYYMMDD.json, 供情绪时序/研判验证/极端对照)
    try:
        from analysis.review_history import save_from_result
        hist_path = save_from_result(result)
        if verbose:
            print(f"💾 复盘落盘: {hist_path}", file=sys.stderr)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 复盘落盘失败(不影响报告): {e}", file=sys.stderr)

    return result


def format_report(data: dict) -> str:
    """格式化为文本报告"""
    lines = []
    sep = "=" * 50
    lines.append(sep)
    lines.append(f"  📋 每日复盘 — {data.get('fetch_time', data.get('date', ''))}")
    lines.append(sep)

    # 指数
    indices = data.get('indices', [])
    if indices:
        lines.append("\n【指数概览】")
        for idx in indices:
            pct = idx.get('change_pct', 0)
            arrow = "🔴" if pct < 0 else "🟢" if pct > 0 else "⚪"
            amount_yi = idx.get('amount', 0) / 1e8 if idx.get('amount') else 0
            lines.append(f"  {arrow} {idx['name']}: {idx['price']:.2f} ({pct:+.2f}%) 成交{amount_yi:.0f}亿")

    # 宏观
    macro = data.get('macro', {})
    if macro:
        lines.append("\n【宏观环境】")
        us10y = macro.get('us_treasury_10y')
        fed = macro.get('fed_rate')
        usd = macro.get('usd_cny')
        total_amt = macro.get('total_market_amount', 0)
        if us10y: lines.append(f"  10Y美债: {us10y}%")
        if fed: lines.append(f"  美联储利率: {fed}%")
        if usd: lines.append(f"  美元/人民币: {usd}")
        if total_amt: lines.append(f"  A股总成交额: {total_amt}亿")
        for k, name in [('gold', 'COMEX黄金'), ('silver', 'COMEX白银'), ('crude', 'WTI原油')]:
            c = macro.get(k)
            if c:
                lines.append(f"  {name}: {c['price']:.2f} ({c['change_pct']:+.2f}%)")

    # 市场宽度
    breadth = data.get('breadth', {})
    if breadth.get('up') or breadth.get('down'):
        lines.append(f"\n【市场宽度】")
        lines.append(f"  上涨: {breadth['up']}  下跌: {breadth['down']}  平盘: {breadth.get('flat', 0)}")
        lines.append(f"  涨停: {breadth.get('limit_up', 0)}  跌停: {breadth.get('limit_down', 0)}")

    # 概念主力资金流 Top10
    concepts_fund = data.get('concepts_fund', [])
    if concepts_fund:
        fb = '（⚠️降级全口径）' if data.get('concepts_fund_fallback') else ''
        lines.append(f"\n【概念主力净流入 Top10】{fb}")
        for i, c in enumerate(concepts_fund, 1):
            net = c.get('net', 0)
            anet = c.get('active_net')
            pct = c.get('change_pct', 0)
            leader = c.get('leader', '')
            dv = c.get('diverge', '')
            dv_tag = ' ⚠派发嫌疑' if dv == 'distribution' else (' 吸筹' if dv == 'absorb' else '')
            anet_s = f"主动{anet:+6.2f}亿" if anet is not None else "主动  —   "
            lines.append(f"  {i:2d}. {c['name']:<10s} 主力{net:>6.2f}亿 {anet_s} 涨跌{pct:>5.2f}% 领涨:{leader}{dv_tag}")

    # 概念涨幅 Top10
    concepts_change = data.get('concepts_change', [])
    if concepts_change:
        lines.append(f"\n【概念涨幅 Top10】")
        for i, c in enumerate(concepts_change, 1):
            net = c.get('net', 0)
            anet = c.get('active_net')
            pct = c.get('change_pct', 0)
            leader = c.get('leader', '')
            anet_s = f"主动{anet:+6.2f}亿" if anet is not None else ""
            lines.append(f"  {i:2d}. {c['name']:<10s} 涨跌{pct:>5.2f}% 主力{net:>6.2f}亿 {anet_s} 领涨:{leader}")

    # 指数短线指引
    indices_with_ti = [idx for idx in indices if idx.get('technical_indicators')]
    if indices_with_ti:
        lines.append("\n【大盘短线指引】")
        for idx in indices_with_ti:
            ti = idx['technical_indicators']
            st = ti.get('short_term', {})
            score = st.get('score', 0)
            advice = st.get('advice', '')
            ma = ti.get('ma', {})
            kdj = ti.get('kdj', {})
            macd_info = ti.get('macd', {})
            lines.append(f"  {idx['name']}: {score:+d}分 → {advice}")
            detail_parts = []
            if ma.get('arrangement'): detail_parts.append(f"均线{ma['arrangement']}")
            if kdj.get('cross'): detail_parts.append(f"KDJ{kdj['cross']}")
            if macd_info.get('cross'): detail_parts.append(f"MACD{macd_info['cross']}")
            if ti.get('vol_price', {}).get('desc'): detail_parts.append(ti['vol_price']['desc'])
            if detail_parts:
                lines.append(f"    {' / '.join(detail_parts)}")

    # 持仓
    portfolio = data.get('portfolio', [])
    if portfolio:
        lines.append(f"\n【持仓明细】")
        for p in portfolio:
            price = p.get('price', 0)
            pct = p.get('change_pct', 0)
            lines.append(f"  {p['name']}({p['code']}) ¥{price:.2f} {pct:+.2f}% PE={p.get('pe','--')} 持仓{p.get('shares',0)}股")

    lines.append(f"\n{sep}")
    return "\n".join(lines)
