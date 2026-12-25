# -*- coding: utf-8 -*-
"""新机会扫描 — OPPORTUNITY_SCAN_DESIGN.md (v3, 2026-12-17确认)

短期信号(导火索) + 长期价值(目标) 双维度, 对未持仓机会票做LLM逻辑梳理。

v3统一池两级漏斗 (全程脚本化, LLM只在最后一环):
  1. 合并去重: A类新进TOP50 + B类点火L1全触发池(full_pool, 含散票) → 统一池(~70-90只)
     旧ignition文件无full_pool时B类降级二期逻辑(事件卡片内首放低位)
  2. 基础富化: 腾讯批量实时 + K线分位/首放/形态(缺者补算) + 财务质量(全池)
  3. 一票否决(脚本): 下跌中继/ST/一字板/无财务数据/K线不足
  4. 五条硬筛(脚本, 2026-12-17决议): 净现比>0.5(最新期OR年报二选一)/毛利率>15%
     /市值≥30亿/商誉净资产比≤30%(缺失=通过)/成交额≥2亿
  5. 粗筛分排序(脚本0-100): 位置30+放量25+形态20+共振15+流动性10+负债率±3
  6. TopN≤15 → 终局富化(主营/公告/新闻) → LLM判定(score/entry_trigger/action不动)
  7. 展示: 粗筛分Top10完整卡片, 其余折叠列名; funnel漏斗统计落盘(试运行观测)

- LLM: 复用 llm_interpret._call_llm_json (qwen3.6-flash/temp=0/config读key)
- 缓存: cache/review_history/opportunity_cache_YYYYMMDD.json (输入hash不变0调用)
- 降级: 单票失败输出纯数据行; 整体失败 result['opportunity_degraded']=True, 不阻塞
- 红线: 成交额只用缓存/腾讯实时index37, K线备源只吃close/volume (AGENTS.md)
"""

import os
import sys
import json
import time
import hashlib
from datetime import datetime

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)
_DC = os.path.join(_BASE, "scripts", "daily_content")
if _DC not in sys.path:
    sys.path.insert(0, _DC)

CACHE_DIR = os.path.join(_BASE, "cache", "review_history")
IGNITION_DIR = os.path.join(_BASE, "output", "daily_content")

MAX_TOTAL = 15       # 每日进LLM精判上限(粗筛分TopN)
MAX_NEW_TOP50 = 10   # (降级模式)A类上限
P60_LOW = 50         # (降级模式)B类低位阈值
MAX_NEWS = 4         # 每票新闻标题数
MAX_ANN = 4          # 每票公告标题数
MAX_WATCHLIST = 3        # v2-A: watchlist每日限额 (极端日2)
MAX_WATCHLIST_EXTREME = 2
TRACK_DAYS = 20          # v2-D: 跨天追踪/战绩回看窗口(交易日)
MAX_DISPLAY = 10         # v3: 报告完整卡片展示上限, 其余折叠列名(2026-12-17决议)

# ── v3 五条硬筛阈值 (设计文档§9.4, 2026-12-17决议, 试运行观察) ──
HARD_CASH_RATIO = 0.5      # 净现比 > 0.5 (最新报告期 OR 最近年报, 二选一通过)
HARD_GROSS_MARGIN = 15.0   # 毛利率 > 15%
HARD_MV_MIN = 30.0         # 总市值 ≥ 30亿
HARD_GW_MAX = 30.0         # 商誉/净资产 ≤ 30% (缺失视为通过)
HARD_AMOUNT_MIN_W = 20000  # 成交额 ≥ 2亿 (万元口径)

_ACTIONS = ("watchlist", "observe", "skip")
_SIGNALS = ("strong", "medium", "weak")
_VALUES = ("high", "medium", "low", "unclear")


# ── A类: 新进TOP50 ──

def _load_amount_cache(date_yyyymmdd):
    """读当日成交额缓存(抖音管线15:35落盘), 返回top50列表或None"""
    path = os.path.join(_BASE, "cache", "daily_content",
                        f"stock_amount_cache_{date_yyyymmdd}.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data[:50] if isinstance(data, list) else None
    except (OSError, json.JSONDecodeError):
        return None


def _collect_new_top50(date_yyyymmdd, verbose=True):
    """新进TOP50: 当日top50 - 近5个缓存日top50并集 (口径同generate_new_top50)"""
    today = _load_amount_cache(date_yyyymmdd)
    if not today:
        if verbose:
            print(f"  ⚠️ 无{date_yyyymmdd}成交额缓存, A类跳过")
        return []
    try:
        from cache_dates import load_cache_dates
        all_dates = [d for d in load_cache_dates() if d < date_yyyymmdd][-5:]
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 缓存日期指针读取失败({e}), A类跳过")
        return []
    prev_union = set()
    for d in all_dates:
        prev = _load_amount_cache(d)
        if prev:
            prev_union |= set(i["code"] for i in prev)
    out = []
    for item in today:
        if item["code"] not in prev_union:
            out.append({
                "source": "new_top50",
                "code": item["code"],
                "name": item.get("name", ""),
                "amount": item.get("amount"),   # 元, 来自缓存(新浪口径), 严禁K线volume冒充
            })
    if verbose:
        print(f"  📥 A类新进TOP50: {len(out)}只 (对比近{len(all_dates)}日)")
    return out[:MAX_NEW_TOP50]


# ── B类: 点火L1全触发池 (v3, full_pool) ──

def _collect_full_pool(date_yyyymmdd, exclude_codes, verbose=True):
    """v3: 读ignition_data full_pool(全L1触发池含散票, 已L3富化)。
    旧文件无full_pool字段 → 降级二期逻辑(事件卡片内首放低位)。"""
    path = os.path.join(IGNITION_DIR, f"ignition_data_{date_yyyymmdd}.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        if verbose:
            print(f"  ⚠️ 无{date_yyyymmdd}点火数据, B类跳过")
        return [], False
    full = data.get("full_pool")
    if not full:
        if verbose:
            print(f"  ⚠️ 点火数据无full_pool(旧格式), B类降级二期逻辑")
        return _collect_ignition_burst_legacy(data, exclude_codes, verbose), False
    cands = []
    for s in full:
        if s.get("code") in exclude_codes:
            continue
        cands.append({
            "source": "ignition_pool",
            "event_rank": s.get("event_rank"),
            "event_name": s.get("event_name") or "",
            "code": s.get("code"),
            "name": s.get("name", ""),
            "price": s.get("price"),
            "open": s.get("open"), "high": s.get("high"), "low": s.get("low"),
            "change_pct": s.get("change_pct"),
            "amount_w": s.get("amount_w"),       # 万元(腾讯实时index37口径)
            "turnover": s.get("turnover"),
            "volume_ratio": s.get("volume_ratio"),
            "p60": s.get("p60"),
            "p250": s.get("p250"),
            "vol_tag": s.get("vol_tag"),
            "shape": s.get("shape", ""),
            "business": s.get("business", ""),
            "concepts": (s.get("concepts") or [])[:5],
            "is_limit_up": s.get("is_limit_up", False),
            "lianban": s.get("lianban", 1),
            "relay_suspect": s.get("relay_suspect"),
            "drawdown": s.get("drawdown"),
            "prior_20d": s.get("prior_20d"),
        })
    if verbose:
        n_ev = sum(1 for c in cands if c["event_rank"])
        print(f"  📥 B类点火全触发池: {len(cands)}只 (事件成员{n_ev} + 散票{len(cands)-n_ev})")
    return cands, True


def _collect_ignition_burst_legacy(data, exclude_codes, verbose=True):
    """(降级) 二期逻辑: 事件卡片内 vol_tag=首放 且 p60≤50, 事件top1往前取"""
    cands = []
    for rank, ev in enumerate(data.get("events") or []):
        for s in ev.get("members") or []:
            if s.get("vol_tag") != "首放":
                continue
            if s.get("relay_suspect"):
                continue
            p60 = s.get("p60")
            if p60 is None or p60 > P60_LOW:
                continue
            if s.get("code") in exclude_codes:
                continue
            cands.append({
                "source": "ignition_burst",
                "event_rank": rank + 1,
                "event_name": ev.get("name", ""),
                "code": s.get("code"),
                "name": s.get("name", ""),
                "price": s.get("price"),
                "change_pct": s.get("change_pct"),
                "amount_w": s.get("amount_w"),
                "turnover": s.get("turnover"),
                "volume_ratio": s.get("volume_ratio"),
                "p60": p60,
                "p250": s.get("p250"),
                "shape": s.get("shape", ""),
                "business": s.get("business", ""),
                "concepts": (s.get("concepts_clean") or s.get("concepts") or [])[:5],
                "is_limit_up": s.get("is_limit_up", False),
                "lianban": s.get("lianban", 1),
            })
    cands.sort(key=lambda c: (c["event_rank"], c["p60"]))
    if verbose:
        print(f"  📥 B类(降级)点火首放低位(p60≤{P60_LOW}): 候选{len(cands)}只")
    return cands


# ── 富化 ──

def _batch_tencent(codes):
    """腾讯批量实时: 涨幅/量比/换手/PE/PB/市值。字段索引已验证
    (generate_new_top50.fetch_tencent_extras: 38换手/49量比; daily_report.tencent_detail: 32涨幅/45总市值/46PB/52PE)"""
    out = {}
    if not codes:
        return out
    import requests
    syms = []
    for c in codes:
        prefix = "sh" if c.startswith(("6", "9", "5")) else "sz"
        syms.append(prefix + c)
    for i in range(0, len(syms), 30):
        try:
            r = requests.get("https://qt.gtimg.cn/q=" + ",".join(syms[i:i + 30]), timeout=10)
            r.encoding = "gbk"
            for line in r.text.strip().split(";"):
                line = line.strip()
                if not line or "=" not in line:
                    continue
                parts = line.split("=", 1)[1].strip('"').split("~")
                if len(parts) < 53:
                    continue

                def _f(idx):
                    try:
                        return float(parts[idx]) if parts[idx] else None
                    except (ValueError, IndexError):
                        return None

                out[parts[2]] = {
                    "price": _f(3),
                    "change_pct": _f(32), "turnover": _f(38),
                    "total_mv": _f(45), "pb": _f(46),
                    "volume_ratio": _f(49), "pe": _f(52),
                }
        except Exception:
            continue
        time.sleep(0.3)
    return out


def _enrich_pool(cands, date_yyyymmdd, verbose=True):
    """v3: 全池基础富化 — 腾讯实时 + K线分位/首放/形态(缺者补算) + 财务质量。
    粗筛前需要这些维度; 主营/公告/新闻留给_enrich_final(仅TopN, 省时间省token)。"""
    codes = [c["code"] for c in cands]
    tx = _batch_tencent(codes)
    for c in cands:
        t = tx.get(c["code"], {})
        for k in ("change_pct", "turnover", "total_mv", "pb", "volume_ratio",
                  "pe", "price"):
            if c.get(k) is None and t.get(k) is not None:
                c[k] = t[k]
        # 成交额: A类缓存为元(amount), B类为万元(amount_w); 统一补amount_w(万,腾讯index37口径)
        if c.get("amount_w") is None and c.get("amount"):
            c["amount_w"] = c["amount"] / 1e4

    # K线维度补算: A类独有票(不在L1池)无p60/vol_tag/shape, 现算
    # (只吃close/volume/OHLC, 备源红线合规; 首放/形态口径同l3_enrich)
    need_kline = [c for c in cands if c.get("p60") is None or c.get("vol_tag") in (None, "?")]
    if need_kline and verbose:
        print(f"  📈 K线补算(p60/首放/形态): {len(need_kline)}只")
    if need_kline:
        try:
            from plans.industry_screener import tencent_kline, calc_price_percentile
        except Exception:
            tencent_kline = calc_price_percentile = None
        if tencent_kline:
            for c in need_kline:
                try:
                    klines = tencent_kline(c["code"], days=260)
                    if klines and len(klines) >= 25:
                        price = float(klines[-1][2])
                        c["p60"] = calc_price_percentile(klines, price, 60)
                        c["p250"] = calc_price_percentile(klines, price, 250)
                        vols = [float(k[5]) for k in klines]
                        today_vol = vols[-1]
                        hist = vols[:-1]
                        burst_n = 0
                        first_burst = False
                        if len(hist) >= 20:
                            base20 = sum(hist[-20:]) / 20
                            if base20 > 0 and today_vol > base20 * 1.5:
                                for j in range(len(hist) - 20, len(hist)):
                                    if j < 20:
                                        continue
                                    b = sum(hist[j - 20:j]) / 20
                                    if b > 0 and hist[j] > b * 1.5:
                                        burst_n += 1
                                first_burst = burst_n == 0
                        c["vol_tag"] = "首放" if first_burst else f"第{burst_n + 1}次"
                        c["burst_n"] = burst_n
                except Exception:
                    pass
                time.sleep(0.3)

    # 财务质量(全池, 东财财务摘要持久缓存TTL90天; 旧缓存缺cash_ratio_ann自动重抓)
    try:
        from collectors.fin_quality import get_or_fetch_fin_quality
        fq = get_or_fetch_fin_quality(codes, verbose=verbose)
        for c in cands:
            if c["code"] in fq:
                c["fin"] = fq[c["code"]]
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 盈利质量采集失败(降级): {e}")
    return cands


def _enrich_final(cands, date_yyyymmdd, verbose=True):
    """v3: 终局富化 — 主营 + 公告/新闻标题, 只对粗筛后TopN执行(省时间)"""
    a_codes = [c["code"] for c in cands if not c.get("business")]
    if a_codes:
        try:
            from collectors.ths_stock_business import get_or_fetch_business
            biz = get_or_fetch_business(a_codes, verbose=False)
            for c in cands:
                if not c.get("business"):
                    c["business"] = biz.get(c["code"], "")
        except Exception as e:
            if verbose:
                print(f"  ⚠️ 主营采集失败(降级): {e}")
    try:
        from plans.daily_report import fetch_announcements, fetch_stock_news
    except Exception:
        fetch_announcements = fetch_stock_news = None
    if fetch_announcements:
        for c in cands:
            try:
                c["announcements"] = fetch_announcements(c["code"], max_items=MAX_ANN)
            except Exception:
                c["announcements"] = []
            try:
                c["news"] = fetch_stock_news(c["name"], max_items=MAX_NEWS)
            except Exception:
                c["news"] = []
            time.sleep(0.5)
    return cands


def _enrich(cands, date_yyyymmdd, verbose=True):
    """(降级模式兼容) 旧接口: 基础+终局富化一把梭"""
    _enrich_pool(cands, date_yyyymmdd, verbose=verbose)
    return _enrich_final(cands, date_yyyymmdd, verbose=verbose)


# ── v3: 一票否决 + 五条硬筛 + 粗筛分 (设计文档§9.3-9.5, 全脚本零LLM) ──

def _veto_check(c):
    """一票否决。返回None=通过, 否则死因字符串。"""
    name = c.get("name") or ""
    if name.startswith(("ST", "*ST", "退")):
        return "ST/退市"
    if c.get("relay_suspect"):
        return f"下跌中继({c.get('relay_reason') or '嫌疑'})"
    # 一字板: 涨停且开=高=低 (买不进; 普通涨停保留, 形态分降权)
    o, h, l = c.get("open"), c.get("high"), c.get("low")
    if c.get("is_limit_up") and o and h and l and o == h == l:
        return "一字板买不进"
    if c.get("p60") is None:
        return "K线不足/上市<60日"
    return None


def _hard_check(c):
    """五条硬筛(2026-12-17决议)。返回None=通过, 否则死因字符串(带实际数值)。"""
    fin = c.get("fin")
    if not fin:
        return "无财务数据(次新/采集失败)"
    # 1. 净现比>0.5: 最新报告期直接过; 为负/不达标时年报救回仅当净利同比≥0
    #    (2026-12-17决议: 利润还在增长=回款节奏问题可救; 利润下滑+现金流为负=双杀不救)
    cr, cr_ann = fin.get("cash_ratio"), fin.get("cash_ratio_ann")
    np_yoy = fin.get("np_yoy")
    latest_ok = cr is not None and cr > HARD_CASH_RATIO
    ann_ok = (cr_ann is not None and cr_ann > HARD_CASH_RATIO
              and np_yoy is not None and np_yoy >= 0)
    if fin.get("loss") or not (latest_ok or ann_ok):
        return (f"净现比{cr if cr is not None else '亏损'}/"
                f"年报{cr_ann if cr_ann is not None else '—'}≤{HARD_CASH_RATIO}")
    # 2. 毛利率>15% (底线, 最新报告期)
    gm = fin.get("gross_margin")
    if gm is None or gm <= HARD_GROSS_MARGIN:
        return f"毛利率{gm if gm is not None else '—'}%≤{HARD_GROSS_MARGIN:.0f}%"
    # 3. 总市值≥30亿
    mv = c.get("total_mv")
    if mv is None or mv < HARD_MV_MIN:
        return f"市值{mv if mv is not None else '—'}亿<{HARD_MV_MIN:.0f}亿"
    # 4. 商誉/净资产≤30% (缺失=通过, 无商誉是常态)
    gw = fin.get("gw_ratio")
    if gw is not None and gw > HARD_GW_MAX:
        return f"商誉/净资产{gw}%>{HARD_GW_MAX:.0f}%"
    # 5. 成交额≥2亿 (万口径; B类腾讯index37/A类新浪缓存换算, 严禁K线volume)
    amt_w = c.get("amount_w")
    if amt_w is None or amt_w < HARD_AMOUNT_MIN_W:
        return f"成交额{(amt_w or 0)/1e4:.1f}亿<{HARD_AMOUNT_MIN_W/1e4:.0f}亿"
    return None


def _coarse_score(c):
    """粗筛分0-100+分项明细 (设计文档§9.5, 权重为试运行初值, 战绩回头校准)"""
    # 位置 30
    p60 = c.get("p60") or 100
    if p60 <= 30:
        s_pos = 30
    elif p60 <= 50:
        s_pos = 21
    elif p60 <= 70:
        s_pos = 12
    else:
        s_pos = max(0, round(12 * (100 - p60) / 30))
    # 放量质量 25 = vol_tag(16) + 量比(9)
    vt = c.get("vol_tag") or "?"
    s_vol = {"首放": 16}.get(vt, 10 if vt == "第2次" else 5)
    vr = c.get("volume_ratio") or 0
    if 2 <= vr <= 5:
        s_vr = 9
    elif 5 < vr <= 8:
        s_vr = 5
    elif vr > 8:
        s_vr = 2
    else:
        s_vr = 4    # <2: A类未触发放量的成交额异动票
    s_burst = s_vol + s_vr
    # 当日形态 20
    shape = c.get("shape") or ""
    if "长阳点火" in shape:
        s_shape = 18
    elif c.get("is_limit_up"):
        s_shape = 12          # 涨停: 买不进降权(但非一字板)
    elif shape == "阳线" or "🔥涨停" in shape:
        s_shape = 14 if shape == "阳线" else 12
    elif shape in ("十字星",) or "长下影" in shape:
        s_shape = 10
    elif shape == "阴线":
        s_shape = 6
    elif "长上影" in shape:
        s_shape = 3
    else:
        s_shape = 10          # 未知/A类无shape: 中性
    # 板块共振 15
    er = c.get("event_rank")
    if er and er <= 2:
        s_res = 15
    elif er:
        s_res = 11
    elif c.get("source") == "ignition_pool":
        s_res = 8             # L1触发散票
    else:
        s_res = 6             # A类纯成交额异动
    # 流动性 10
    to = c.get("turnover") or 0
    if 5 <= to <= 15:
        s_liq = 10
    elif 3 <= to < 5 or 15 < to <= 25:
        s_liq = 7
    else:
        s_liq = 4
    # 负债率调节 ±3 (不作硬筛, 2026-12-17决议)
    dr = (c.get("fin") or {}).get("debt_ratio")
    s_debt = 3 if (dr is not None and dr <= 50) else (-3 if (dr is not None and dr > 70) else 0)
    total = s_pos + s_burst + s_shape + s_res + s_liq + s_debt
    detail = {"位置": s_pos, "放量": s_burst, "形态": s_shape,
              "共振": s_res, "流动性": s_liq, "负债率": s_debt}
    return max(0, min(100, total)), detail


# ── LLM判定 ──

_JUDGE_TMPL = '''你是A股机会研究助手。一只未持仓的票今天出现异动信号, 请梳理其逻辑: 短期信号是导火索, 最终目标是找到长期值得投资的票。

【股票】{name}({code})
【信号来源】{source_desc}
【行情快照】涨幅{change_pct}% | 换手{turnover}% | 量比{volume_ratio} | 60日位置分位{p60} | 250日位置分位{p250} | PE {pe} | PB {pb} | 总市值{total_mv}亿
【财务质量】{fin_desc}
【主营业务】{business}
【概念标签】{concepts}
【今日公告标题】
{announcements}
【近期新闻标题】
{news}

请输出:
1. catalyst: 催化归因。type三选一: announcement(公告驱动)/news(新闻驱动)/none(无明显消息, 纯资金行为); summary一句话(≤30字)说明为什么今天放量
2. signal_quality: 短期信号质量 strong/medium/weak。考量: 放量位置(p60低+首放更好)、是否一字板买不进、涨幅是否已透支、巨量绿柱风险、大盘放量日权重票自然进榜属弱信号。strong必须稀缺——只有"低位首放+催化明确+当日量价配合好"才够格, 拿不准就给medium或weak
3. value_rating: 长期投资价值 high/medium/low/unclear。考量: 行业空间与景气度、主营竞争地位、估值(PE/PB)合理性、市值体量、盈利质量与成长性(净现比<1或亏损/现金流为负=利润含金量差, 净利同比反映成长; 毛利率须结合所处行业判断, 不设固定阈值——白酒90%与制造业20%都正常, 高毛利提示定价权/技术含量)。仅凭标题信息无法判断时给unclear, 不要编造
4. value_logic: 长期逻辑一句话(≤40字), value_rating为high/medium时必填, 其他可空
5. score: 0-100综合分(整数), 用于同批候选排序。打分标准: 短期信号0-40分(strong=30-40, medium=15-29, weak=0-14) + 长期价值0-40分(high=30-40, medium=15-29, low/unclear=0-14) + 位置与量价配合0-20分(p60低位+温和放量=15-20; 高位滞涨/巨量分歧/一字板=0-5)
6. entry_trigger: 明确的买入触发条件(≤40字), watchlist/observe必填, skip可空。要可执行可验证, 例如"缩量回踩MA10企稳介入"/"放量突破前高X.XX元跟进"/"待业绩预告落地后评估"。禁止空话(如"逢低买入")
7. action: watchlist(短期信号+长期价值双好, 建议加入自选跟踪)/observe(单边好, 继续观察)/skip(双弱或纯炒作无长期价值, 放弃)。规则: signal_quality≥medium且value_rating≥medium→watchlist; 单边好→observe; 其余→skip
8. reason: 建议理由一句话(≤40字), 不要重复催化摘要的措辞

严格输出JSON对象, 无其他文字:
{{"catalyst":{{"type":"none","summary":"..."}},"signal_quality":"medium","value_rating":"medium","value_logic":"...","score":50,"entry_trigger":"...","action":"observe","reason":"..."}}'''


def _fmt_num(v, suffix=""):
    if v is None:
        return "—"
    try:
        return f"{float(v):.1f}{suffix}"
    except (TypeError, ValueError):
        return "—"


def _fmt_period(p):
    """20260930 → 26Q3"""
    try:
        y, m = str(p)[2:4], str(p)[4:6]
        q = {"03": "Q1", "06": "Q2", "09": "Q3", "12": "年报"}.get(m, m)
        return f"{y}{q}"
    except Exception:
        return str(p or "")


def _fmt_fin(c):
    """财务质量描述行 (2026-12-04, 数据源collectors/fin_quality)。
    净现比口径: 净利>0才算比率; 净利>0但现金流<0=⚠利润无现金支撑; 亏损=无比率意义。"""
    fin = c.get("fin")
    if not fin:
        return "(无财务数据)"
    parts = [f"报告期{_fmt_period(fin.get('period'))}"]
    if fin.get("loss"):
        parts.append("归母净利润: 亏损⚠️(净现比无意义)")
    elif fin.get("cash_ratio") is not None:
        ocf_neg = (fin.get("ocf") or 0) < 0
        cr = fin["cash_ratio"]
        cr_ann = fin.get("cash_ratio_ann")
        if ocf_neg or cr <= 0.5:
            # 最新期不达标但通过年报救回(净利同比≥0, 2026-12-17决议): 展示通过路径
            if cr_ann is not None and cr_ann > 0.5:
                parts.append(f"净现比{cr}⚠(当期现金流弱, 年报净现比{cr_ann}达标救回"
                             f"{'、利润仍在增长属节奏问题' if (fin.get('np_yoy') or 0) >= 0 else ''})")
            elif ocf_neg:
                parts.append(f"净现比{cr}(经营现金流为负⚠️利润无现金支撑)")
            else:
                parts.append(f"净现比{cr}(现金流弱于利润)")
        else:
            parts.append(f"净现比{cr}(利润现金支撑好)")
    if fin.get("np_yoy") is not None:
        parts.append(f"归母净利同比{fin['np_yoy']:+.1f}%")
    if fin.get("gross_margin") is not None:
        parts.append(f"毛利率{fin['gross_margin']:.1f}%")
    if fin.get("debt_ratio") is not None and fin["debt_ratio"] > 70:
        parts.append(f"资产负债率{fin['debt_ratio']:.0f}%⚠️偏高")
    if fin.get("gw_ratio") is not None and fin["gw_ratio"] > 30:
        parts.append(f"商誉/净资产{fin['gw_ratio']:.0f}%⚠️减值风险")
    return " | ".join(parts)


def _build_prompt(c):
    if c["source"] == "new_top50":
        amt = c.get("amount")
        src = f"新进成交额TOP50 (成交额{_fmt_num((amt or 0)/1e8)}亿, 近5日首次进榜)"
    elif c.get("event_rank"):
        src = (f"点火雷达TOP{c.get('event_rank')}事件「{c.get('event_name')}」成员 "
               f"(放量: {c.get('vol_tag') or '—'}, 形态: {c.get('shape') or '—'}"
               f"{', 涨停' if c.get('is_limit_up') else ''}"
               f"{', 连板' + str(c.get('lianban')) if (c.get('lianban') or 1) > 1 else ''})")
    elif c["source"] == "ignition_pool":
        src = (f"点火雷达L1放量触发(散票, 未聚成事件) "
               f"(放量: {c.get('vol_tag') or '—'}, 形态: {c.get('shape') or '—'}"
               f"{', 涨停' if c.get('is_limit_up') else ''}"
               f"{', 连板' + str(c.get('lianban')) if (c.get('lianban') or 1) > 1 else ''})")
    else:
        src = (f"点火首放低位股 (TOP{c.get('event_rank')}事件「{c.get('event_name')}」, "
               f"形态: {c.get('shape') or '—'})")
    ann = "\n".join(f'- [{a.get("date")}] {a.get("title")}'
                    for a in (c.get("announcements") or [])) or "(无)"
    news = "\n".join(f'- [{n.get("date")}] {n.get("title")} ({n.get("media", "")})'
                     for n in (c.get("news") or [])) or "(无)"
    return _JUDGE_TMPL.format(
        name=c.get("name", ""), code=c.get("code", ""),
        source_desc=src,
        change_pct=_fmt_num(c.get("change_pct")),
        turnover=_fmt_num(c.get("turnover")),
        volume_ratio=_fmt_num(c.get("volume_ratio")),
        p60=_fmt_num(c.get("p60")), p250=_fmt_num(c.get("p250")),
        pe=_fmt_num(c.get("pe")), pb=_fmt_num(c.get("pb")),
        total_mv=_fmt_num(c.get("total_mv")),
        fin_desc=_fmt_fin(c),
        business=(c.get("business") or "(未知)")[:150],
        concepts="、".join(c.get("concepts") or []) or "(无)",
        announcements=ann, news=news,
    )


def _clamp_score(v):
    """v2-A: score解析失败/越界归0-100, 无法解析给0(排最后)"""
    try:
        s = float(v)
        return max(0, min(100, int(round(s))))
    except (TypeError, ValueError):
        return 0


def _cache_path(date_yyyymmdd):
    return os.path.join(CACHE_DIR, f"opportunity_cache_{date_yyyymmdd}.json")


def _load_cache(date_yyyymmdd):
    try:
        with open(_cache_path(date_yyyymmdd), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(date_yyyymmdd, cache):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = _cache_path(date_yyyymmdd)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _judge_one(c, cache, verbose=True):
    """单票LLM判定, 带缓存。失败返回None(降级纯数据行)。"""
    from analysis.llm_interpret import _call_llm_json
    prompt = _build_prompt(c)
    ih = hashlib.md5(prompt.encode("utf-8")).hexdigest()[:16]
    code = c["code"]
    cached = cache.get(code)
    if cached and cached.get("input_hash") == ih:
        if verbose:
            print(f"  🔭 {c.get('name')}: 缓存命中 [{cached['judge'].get('action')}]")
        return cached["judge"]
    try:
        obj = _call_llm_json(prompt, max_tokens=800)
    except Exception as e:
        if verbose:
            print(f"  ⚠️ {c.get('name')} LLM判定失败(降级纯数据): {e}")
        return None
    cat = obj.get("catalyst")
    if not isinstance(cat, dict):
        cat = {}
    judge = {
        "catalyst": {
            "type": cat.get("type") if cat.get("type") in ("announcement", "news", "none") else "none",
            "summary": str(cat.get("summary", ""))[:80],
        },
        "signal_quality": obj.get("signal_quality") if obj.get("signal_quality") in _SIGNALS else "weak",
        "value_rating": obj.get("value_rating") if obj.get("value_rating") in _VALUES else "unclear",
        "value_logic": str(obj.get("value_logic", ""))[:100],
        "score": _clamp_score(obj.get("score")),
        "entry_trigger": str(obj.get("entry_trigger", ""))[:80],
        "action": obj.get("action") if obj.get("action") in _ACTIONS else "skip",
        "reason": str(obj.get("reason", ""))[:80],
    }
    # action规则兜底校验 (设计§四: 双好→watchlist)
    if judge["action"] == "watchlist" and not (
            judge["signal_quality"] in ("strong", "medium")
            and judge["value_rating"] in ("high", "medium")):
        judge["action"] = "observe"
    cache[code] = {"input_hash": ih, "judge": judge}
    _save_cache(c.get("_date"), cache)
    if verbose:
        print(f"  🔭 {c.get('name')}: [{judge['action']}] 信号{judge['signal_quality']}/"
              f"价值{judge['value_rating']} — {judge['reason']}")
    return judge


# ── v2-D: 跨天追踪 + 历史watchlist战绩 ──

def _load_track_history(date_yyyymmdd):
    """回看近TRACK_DAYS个交易日落盘记录, 返回 {code: [{date, price, action, name}]} (不含当日)"""
    out = {}
    try:
        from analysis.review_history import load_recent
        for rec in load_recent(0, before=date_yyyymmdd)[-TRACK_DAYS:]:
            d = (rec.get("date") or "").replace("-", "")
            scan = rec.get("opportunity_scan") or {}
            for c in scan.get("candidates") or []:
                code = c.get("code")
                if not code:
                    continue
                out.setdefault(code, []).append({
                    "date": d, "price": c.get("price"),
                    "action": (c.get("judge") or {}).get("action"),
                    "name": c.get("name", ""),
                })
    except Exception:
        pass
    for v in out.values():
        v.sort(key=lambda x: x["date"])
    return out


def _annotate_track(cands, history):
    """每票标注入池次数/首推日期/首推以来涨跌% (旧记录无price则涨幅为None)"""
    for c in cands:
        h = history.get(c["code"])
        if not h:
            c["times"] = 1
            continue
        c["times"] = len(h) + 1
        first = h[0]
        c["first_date"] = first.get("date")
        fp, cp = first.get("price"), c.get("price")
        if fp and cp:
            c["since_first_pct"] = round((cp - fp) / fp * 100, 2)


def _stage_returns(code, first_date, first_price):
    """按首推日T0对齐交易日, 返回 {1: T+1收盘涨幅%, 3: ..., 5: ...} (未满天数=None)。
    K线只吃close (红线合规)。腾讯K线失败返回 {}。"""
    out = {}
    try:
        from plans.industry_screener import tencent_kline
        klines = tencent_kline(code, days=60)
    except Exception:
        return out
    if not klines or len(klines) < 2:
        return out
    d0 = f"{first_date[:4]}-{first_date[4:6]}-{first_date[6:]}"
    # 基准: 首推日当天K线(或其后第一根); T+N = 基准后第N根交易日收盘
    base = None
    for i, k in enumerate(klines):
        if str(k[0]) >= d0:
            base = i
            break
    if base is None or not first_price:
        return out
    for n in (1, 3, 5):
        j = base + n
        if j < len(klines):
            try:
                c = float(klines[j][2])
                out[n] = round((c - first_price) / first_price * 100, 2)
            except (TypeError, ValueError, IndexError):
                pass
    return out


def _watchlist_performance(date_yyyymmdd, verbose=True):
    """历史watchlist战绩: 近TRACK_DAYS日曾判watchlist的票(不含当日), 首推价→今日现价。
    v4分层(2026-12-25): 每票按首推日T0对齐交易日增算 T+1/T+3/T+5 收盘涨幅,
    stages汇总各档胜率/均收益(未满天数不计入), 用于判定推荐的有效持有期。
    返回 {win, total, avg_pct, stages:[{label,n,win,avg_pct}], items:[...含p1/p3/p5]}"""
    try:
        from analysis.review_history import load_recent
        recs = load_recent(0, before=date_yyyymmdd)[-TRACK_DAYS:]
    except Exception:
        return None
    first_map = {}   # code -> {date, price, name} 只记最早一次watchlist
    for rec in recs:
        d = (rec.get("date") or "").replace("-", "")
        for c in (rec.get("opportunity_scan") or {}).get("candidates") or []:
            j = c.get("judge") or {}
            if j.get("action") != "watchlist":
                continue
            code = c.get("code")
            if not code or c.get("price") is None:
                continue
            if code not in first_map or d < first_map[code]["date"]:
                first_map[code] = {"date": d, "price": c["price"], "name": c.get("name", "")}
    if not first_map:
        return None
    codes = list(first_map.keys())
    tx = _batch_tencent(codes)
    items, wins = [], 0
    stage_acc = {1: [], 3: [], 5: []}   # 档位 -> 涨幅样本列表
    for code, info in first_map.items():
        now_price = (tx.get(code) or {}).get("price")
        if not now_price or not info["price"]:
            continue
        pct = round((now_price - info["price"]) / info["price"] * 100, 2)
        st = _stage_returns(code, info["date"], info["price"])
        it = {"code": code, "name": info["name"], "first_date": info["date"],
              "first_price": info["price"], "now_price": now_price, "pct": pct,
              "p1": st.get(1), "p3": st.get(3), "p5": st.get(5)}
        items.append(it)
        for n in (1, 3, 5):
            if st.get(n) is not None:
                stage_acc[n].append(st[n])
        if pct > 0:
            wins += 1
    items.sort(key=lambda x: -x["pct"])
    if not items:
        return None
    stages = []
    for label, n in (("次日", 1), ("3日", 3), ("5日", 5)):
        vals = stage_acc[n]
        if vals:
            stages.append({"label": label, "n": len(vals),
                           "win": sum(1 for v in vals if v > 0),
                           "avg_pct": round(sum(vals) / len(vals), 2)})
        else:
            stages.append({"label": label, "n": 0, "win": 0, "avg_pct": None})
    # 至今档 = 全部item的pct
    stages.append({"label": "至今", "n": len(items), "win": wins,
                   "avg_pct": round(sum(i["pct"] for i in items) / len(items), 2)})
    perf = {"win": wins, "total": len(items),
            "avg_pct": round(sum(i["pct"] for i in items) / len(items), 2),
            "stages": stages, "items": items}
    if verbose:
        stage_str = " ".join(
            f"{s['label']}:{s['win']}/{s['n']}({s['avg_pct']:+.2f}%)" if s["n"] else f"{s['label']}:-"
            for s in stages)
        print(f"  🔭 历史watchlist战绩(分层): {stage_str}")
    return perf


# ── 主入口 ──

def collect_candidates(date_yyyymmdd, verbose=True):
    """v3: 统一池 = A类新进TOP50 + B类点火全触发池, 合并去重(同票保留B类富化数据,
    标also_new_top50)。旧点火文件无full_pool时降级二期逻辑。
    返回 (cands, funnel) — funnel为试运行观测统计。"""
    a = _collect_new_top50(date_yyyymmdd, verbose=verbose)
    a_codes = set(c["code"] for c in a)
    b, is_v3 = _collect_full_pool(date_yyyymmdd, exclude_codes=set(), verbose=verbose)
    b_codes = set(c["code"] for c in b)

    funnel = {"mode": "v3" if is_v3 else "legacy",
              "a_total": len(a), "b_total": len(b),
              "merged": 0, "veto": {}, "hard": {}, "passed": 0, "topn": 0}

    # 合并去重: B类数据更全(L3已富化), 同票以B为主并标记A身份
    merged = []
    for c in b:
        if c["code"] in a_codes:
            c["also_new_top50"] = True
            # A类缓存的成交额(元)兜底B类amount_w缺失
            a_item = next((x for x in a if x["code"] == c["code"]), None)
            if a_item and c.get("amount_w") is None and a_item.get("amount"):
                c["amount_w"] = a_item["amount"] / 1e4
        merged.append(c)
    for c in a:
        if c["code"] not in b_codes:
            c["also_new_top50"] = True
            merged.append(c)
    funnel["merged"] = len(merged)
    if not is_v3:
        merged = merged[:MAX_TOTAL]   # 降级模式: 沿用二期截断
    if verbose:
        print(f"  🔭 统一池合并去重: {len(merged)}只 (A类{len(a)} + B类{len(b)}, "
              f"重叠{len(a_codes & b_codes)}) [mode={funnel['mode']}]")
    return merged, funnel


def _run_funnel(cands, funnel, is_v3, verbose=True):
    """v3漏斗: 全池富化 → 一票否决 → 五条硬筛 → 粗筛分排序 → TopN截断。
    降级模式(legacy)直接走旧路(富化后全进LLM, 上限15)。返回进LLM的候选。"""
    if verbose:
        print(f"  🔭 基础富化(行情/K线/财务, 全池{len(cands)}只)…")
    _enrich_pool(cands, None, verbose=verbose)
    if not is_v3:
        return cands[:MAX_TOTAL]

    survivors = []
    for c in cands:
        why = _veto_check(c)
        if why:
            funnel["veto"].setdefault(why.split("(")[0], []).append(
                f"{c.get('name')}:{why}")
            c["_rejected"] = why
            continue
        why = _hard_check(c)
        if why:
            key = "其他"
            for prefix, label in (("净现比", "净现比≤0.5"), ("毛利率", "毛利率≤15%"),
                                  ("市值", "市值<30亿"), ("商誉", "商誉>30%"),
                                  ("成交额", "成交额<2亿"), ("无财务数据", "无财务数据")):
                if why.startswith(prefix):
                    key = label
                    break
            funnel["hard"].setdefault(key, []).append(f"{c.get('name')}:{why}")
            c["_rejected"] = why
            continue
        survivors.append(c)
    for c in survivors:
        c["coarse_score"], c["coarse_detail"] = _coarse_score(c)
    survivors.sort(key=lambda c: -c["coarse_score"])
    funnel["passed"] = len(survivors)
    topn = survivors[:MAX_TOTAL]
    funnel["topn"] = len(topn)
    if verbose:
        nveto = sum(len(v) for v in funnel["veto"].values())
        nhard = sum(len(v) for v in funnel["hard"].values())
        print(f"  🔭 漏斗: 统一池{funnel['merged']} → 否决-{nveto} → 硬筛-{nhard} "
              f"→ 通过{funnel['passed']} → TopN {len(topn)}")
        for k, v in funnel["veto"].items():
            print(f"     [否决] {k}: {len(v)}只")
        for k, v in funnel["hard"].items():
            print(f"     [硬筛] {k}: {len(v)}只")
        if topn:
            print(f"     粗筛分Top5: " + ", ".join(
                f"{c.get('name')}{c['coarse_score']}" for c in topn[:5]))
    return topn


def attach_opportunity(result, verbose=True):
    """daily_report.run() 7f步挂载。result['opportunity_scan'] = {date, candidates, ...}, 每票带judge。
    v3: 统一池粗筛漏斗(脚本) + TopN LLM精判 + 展示限额(Top10卡片, 其余折叠)。
    v2保留: watchlist限额(A) + score排序(A) + 跨天追踪(D) + 历史战绩(D) + 极端日门控(E)。
    任何异常降级不抛出。"""
    date = result.get("date") or datetime.now().strftime("%Y%m%d")
    try:
        cands, funnel = collect_candidates(date, verbose=verbose)
        if not cands:
            result["opportunity_scan"] = {"date": date, "candidates": [],
                                          "funnel": funnel}
            return result
        is_v3 = funnel.get("mode") == "v3"
        topn = _run_funnel(cands, funnel, is_v3, verbose=verbose)
        if verbose:
            print(f"  🔭 终局富化(主营/公告/新闻, TopN {len(topn)}只)…")
        _enrich_final(topn, date, verbose=verbose)
        cache = _load_cache(date)
        degraded = False
        for c in topn:
            c["_date"] = date
            judge = _judge_one(c, cache, verbose=verbose)
            if judge is None:
                degraded = True
            c["judge"] = judge
            c.pop("_date", None)

        # v2-E: 极端行情日门控 (7e已在7f前运行)
        extreme_day = bool((result.get("extreme") or {}).get("triggered"))
        cap = MAX_WATCHLIST_EXTREME if extreme_day else MAX_WATCHLIST

        # v2-A: watchlist限额 — 按score降序保留前cap只, 超额降observe
        wl = sorted([c for c in topn if (c.get("judge") or {}).get("action") == "watchlist"],
                    key=lambda c: -(c["judge"].get("score") or 0))
        for c in wl[cap:]:
            c["judge"]["action"] = "observe"
            c["judge"]["capped_from"] = "watchlist"
        if verbose and len(wl) > cap:
            demoted = "、".join(c.get("name", "") for c in wl[cap:])
            print(f"  🔭 watchlist限额{cap}: {demoted} 降为observe")

        # v2-D: 跨天追踪标注
        try:
            _annotate_track(topn, _load_track_history(date))
        except Exception as e:
            if verbose:
                print(f"  ⚠️ 跨天追踪失败(降级): {e}")

        # 排序: watchlist > observe > skip, 组内judge score降序(v2), 再coarse降序(v3)
        order = {"watchlist": 0, "observe": 1, "skip": 2}
        topn.sort(key=lambda c: (
            order.get((c.get("judge") or {}).get("action"), 3),
            -((c.get("judge") or {}).get("score") or 0),
            -(c.get("coarse_score") or 0),
        ))

        # v3展示限额(2026-12-17决议): 非skip按上述排序取前MAX_DISPLAY出完整卡片,
        # 其余(超额非skip + 全部skip)集中折叠只列名称
        shown = 0
        for c in topn:
            act = (c.get("judge") or {}).get("action")
            if act in ("watchlist", "observe") and shown < MAX_DISPLAY:
                c["display_full"] = True
                shown += 1
            else:
                c["display_full"] = False
        funnel["display_full"] = shown

        scan = {"date": date, "candidates": topn, "funnel": funnel,
                "extreme_day": extreme_day, "watchlist_cap": cap}
        # v2-D: 历史watchlist战绩 (批量行情已缓存友好, 失败降级None)
        try:
            scan["history_perf"] = _watchlist_performance(date, verbose=verbose)
        except Exception as e:
            if verbose:
                print(f"  ⚠️ 历史战绩计算失败(降级): {e}")
        result["opportunity_scan"] = scan
        if degraded:
            result["opportunity_degraded"] = True
    except Exception as e:
        if verbose:
            print(f"  ⚠️ 机会扫描失败(不影响报告): {e}", file=sys.stderr)
        result["opportunity_degraded"] = True
    return result


if __name__ == "__main__":
    # 手动验证: python -m analysis.opportunity_scan 20261117
    date_arg = sys.argv[1] if len(sys.argv) > 1 else datetime.now().strftime("%Y%m%d")
    res = {"date": date_arg}
    attach_opportunity(res, verbose=True)
    scan = res.get("opportunity_scan", {})
    print(f"\n=== {date_arg} 机会扫描: {len(scan.get('candidates', []))}只 ===")
    for c in scan.get("candidates", []):
        j = c.get("judge") or {}
        cat = j.get("catalyst") or {}
        print(f"[{j.get('action', '?')}] {c['name']}({c['code']}) {c['source']} "
              f"信号={j.get('signal_quality')} 价值={j.get('value_rating')} "
              f"催化={cat.get('type') if isinstance(cat, dict) else cat}")
        print(f"    理由: {j.get('reason', '')} | 价值逻辑: {j.get('value_logic', '')}")
