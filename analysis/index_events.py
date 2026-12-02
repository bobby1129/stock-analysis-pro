#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""名单事件监控 (INDEX_EVENTS_DESIGN.md)

双通道捕捉"名单类事件"(指数调样/港股通/风险警示等——非公司公告, 复盘个股三通道打不到):
  通道1 成分名单diff: akshare index_stock_cons_csindex (中证官网当前成分),
        与 cache/index_constituents/<code>.json 旧快照diff, 持仓/自选命中调入调出→事件。
        ⚠ 官方名单生效日才变(2026-12-01验证689009仍在科创50, 12-11生效), 只作确认。
  通道2 Google News RSS关键词扫描(走proxy, extreme_mode._rss_titles同法):
        持仓+自选名 × (剔除/调出/调入/纳入/样本/港股通/ST/立案/退市), pubDate近7日,
        标题级纯规则零LLM, 公告日即可预警(领先生效日约2周)。

入口: attach_index_events(result, verbose) — daily_report.run() 7h步挂载。
缓存: cache/index_events_YYYYMMDD.json (同日重跑不重复扫描);
      cache/index_events_reported.json (RSS已报指纹, 防跨日重复告警)。
落盘: review_history index_events 字段。任何失败降级不阻塞。
"""
import os, sys, re, json, glob, hashlib
from datetime import datetime, timedelta

import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_DIR = os.path.join(_ROOT, 'cache', 'index_constituents')
CACHE_FILE_TPL = os.path.join(_ROOT, 'cache', 'index_events_{date}.json')
REPORTED_FILE = os.path.join(_ROOT, 'cache', 'index_events_reported.json')

# 中证官网可查指数 (深市指数csindex不覆盖, 创业板ETF非期权标的, 暂不纳入)
INDICES = {
    '000688': '科创50',
    '000300': '沪深300',
    '000016': '上证50',
    '000905': '中证500',
}

_PROXIES = {"http": "http://127.0.0.1:10809", "https": "http://127.0.0.1:10809"}
# RSS扫描关键词 (名单类事件+风险警示)
_RSS_KEYWORDS = '剔除 OR 调出 OR 调入 OR 纳入 OR 样本调整 OR 港股通 OR "ST" OR 立案 OR 退市'
_RSS_DAYS = 7
# 标题采信强关键词: RSS query已按引号股票名全文锚定, 采信条件=标题必须含强关键词。
# 调样新闻标题常不含个股名(如"科创50调整指数样本"), 但必含"样本/调样/剔除"类词;
# 标题不含强关键词=正文偶然提及的普通股评噪音(2026-12-02柯力传感误报教训), 丢弃。
_TITLE_KEYWORDS = ('剔除', '调出', '调入', '调样', '样本', '港股通', 'ST', '立案',
                   '退市', '风险警示', '摘牌', '指数')


def _load_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _held_codes(result):
    """持仓+自选 {code: name}"""
    out = {}
    for key in ('portfolio', 'watchlist'):
        for s in result.get(key) or []:
            if isinstance(s, dict) and s.get('code'):
                out[str(s['code'])] = s.get('name') or s['code']
    return out


# ── 通道1: 成分名单diff ──

def diff_constituents(held, verbose=False):
    """拉中证官网当前成分, 与快照diff。返回事件列表(持仓/自选命中才报)。"""
    events = []
    os.makedirs(SNAP_DIR, exist_ok=True)
    for code, iname in INDICES.items():
        snap_path = os.path.join(SNAP_DIR, f'{code}.json')
        try:
            import akshare as ak
            df = ak.index_stock_cons_csindex(symbol=code)
        except Exception as e:
            if verbose:
                print(f'  [index_events] {iname}({code})拉取失败: {e}', file=sys.stderr)
            continue
        try:
            cur = {str(r['成分券代码']).zfill(6): r['成分券名称']
                   for _, r in df.iterrows()}
        except Exception as e:
            if verbose:
                print(f'  [index_events] {iname}({code})解析失败: {e}', file=sys.stderr)
            continue
        if not cur:
            continue
        asof = str(df['日期'].iloc[0]) if '日期' in df.columns else datetime.now().strftime('%Y-%m-%d')
        old = _load_json(snap_path, {}).get('members')
        # 先落新快照(下次diff的基线)
        _save_json(snap_path, {'index_code': code, 'index_name': iname,
                               'asof': asof, 'fetched_at': datetime.now().isoformat(),
                               'members': cur})
        if old is None:
            if verbose:
                print(f'  [index_events] {iname}首次落快照({len(cur)}只), 无基线不diff', file=sys.stderr)
            continue
        added = set(cur) - set(old)
        removed = set(old) - set(cur)
        for c in added & set(held):
            events.append({
                'channel': 'diff', 'level': 'info', 'code': c, 'name': held[c],
                'index': iname, 'direction': 'in', 'asof': asof,
                'text': f'{held[c]}({c}) 调入{iname}(名单日{asof}, 生效日确认)'})
        for c in removed & set(held):
            old_name = old.get(c, held[c])
            events.append({
                'channel': 'diff', 'level': 'alert', 'code': c, 'name': old_name,
                'index': iname, 'direction': 'out', 'asof': asof,
                'text': f'⚠ {old_name}({c}) 被调出{iname}(名单日{asof}生效)——跟踪该指数的被动资金须在生效日卖出, 注意抛压'})
        if verbose and (added or removed):
            print(f'  [index_events] {iname}成分变动: +{sorted(added)} -{sorted(removed)}', file=sys.stderr)
    return events


# ── 通道2: RSS关键词扫描 ──

def _rss_search(query, days=_RSS_DAYS, limit=10):
    """Google News RSS(走proxy), 返回[(title, pubdate)]。失败返回[]。"""
    from urllib.parse import quote as _quote
    url = (f'https://news.google.com/rss/search?q={_quote(query)}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans')
    try:
        r = requests.get(url, proxies=_PROXIES, timeout=15,
                         headers={'User-Agent': 'Mozilla/5.0'})
        items = re.findall(r'<item>.*?<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>'
                           r'.*?<pubDate>(.*?)</pubDate>.*?</item>', r.text, re.S)
        out = []
        cutoff = datetime.now() - timedelta(days=days)
        for title, pub in items[:limit]:
            try:
                pd = datetime.strptime(pub.strip(), '%a, %d %b %Y %H:%M:%S %Z')
            except ValueError:
                continue
            if pd >= cutoff:
                out.append((title.strip(), pd.strftime('%Y-%m-%d')))
        return out
    except Exception:
        return []


def rss_scan(held, verbose=False):
    """对每只持仓/自选扫名单类事件新闻。已报指纹去重。"""
    reported = _load_json(REPORTED_FILE, {})
    events = []
    for code, name in held.items():
        q = f'"{name}" ({_RSS_KEYWORDS})'
        for title, pdate in _rss_search(q):
            fp = hashlib.md5(f'{name}|{title}'.encode()).hexdigest()[:12]
            if fp in reported:
                continue
            # 采信规则(2026-12-02校准): 标题须含强关键词, 且含 股票名/代码 或 指数名。
            # 只有名/码没有关键词=普通股评(柯力传感11-28误报);
            # 只有关键词没有名/码/指数名=正文偶然提及的他司新闻(*ST东智ESG/ST天际误报);
            # "科创50调整指数样本"类标题不含个股名但含指数名, 须放行(公告日预警主场景)。
            if not any(k in title for k in _TITLE_KEYWORDS):
                continue
            named = (name in title) or (code in title)
            indexed = any(ix in title for ix in INDICES.values()) or '港股通' in title
            if not (named or indexed):
                continue
            reported[fp] = {'name': name, 'title': title, 'date': pdate,
                            'reported_at': datetime.now().isoformat()}
            events.append({
                'channel': 'rss', 'level': 'warn', 'code': code, 'name': name,
                'date': pdate, 'text': f'{pdate} {title}',
                'title': title})
            if verbose:
                print(f'  [index_events] RSS命中 {name}: {title} ({pdate})', file=sys.stderr)
    if events:
        _save_json(REPORTED_FILE, reported)
    return events


# ── 挂载入口 ──

def attach_index_events(result, verbose=False):
    """run() 7h步: 名单事件检测, 挂 result['index_events']。任何失败只降级不抛。"""
    date = str(result.get('date') or datetime.now().strftime('%Y%m%d'))
    cache_file = CACHE_FILE_TPL.format(date=date)
    try:
        cached = _load_json(cache_file, None)
        if cached is not None:
            result['index_events'] = cached
            if verbose:
                print(f'📋 名单事件: 缓存命中 {len(cached.get("events", []))}条', file=sys.stderr)
            return
        held = _held_codes(result)
        if not held:
            result['index_events'] = {'date': date, 'events': [], 'note': '无持仓/自选'}
            return
        events = []
        # 通道1: 名单diff (幂等, 任何时候可跑)
        try:
            events += diff_constituents(held, verbose)
        except Exception as e:
            if verbose:
                print(f'  [index_events] diff通道失败: {e}', file=sys.stderr)
        # 通道2: RSS (仅报告日==今天, 防盘前补跑时间窗错位)
        today = datetime.now().strftime('%Y%m%d')
        if date == today:
            try:
                events += rss_scan(held, verbose)
            except Exception as e:
                if verbose:
                    print(f'  [index_events] RSS通道失败: {e}', file=sys.stderr)
        payload = {'date': date, 'events': events,
                   'checked_at': datetime.now().isoformat()}
        _save_json(cache_file, payload)
        result['index_events'] = payload
        if verbose:
            if events:
                print(f'📋 名单事件: {len(events)}条命中', file=sys.stderr)
            else:
                print('📋 名单事件: 无命中', file=sys.stderr)
    except Exception as e:
        result['index_events'] = {'date': date, 'events': [], 'degraded': str(e)}
        if verbose:
            print(f'  ⚠️ 名单事件模块失败(不影响报告): {e}', file=sys.stderr)


if __name__ == '__main__':
    # 手动验证入口: 用真实持仓/自选跑一次
    sys.path.insert(0, _ROOT)
    from plans.daily_report import _get_watchlist, load_config
    cfg = load_config()
    res = {'date': datetime.now().strftime('%Y%m%d'),
           'portfolio': [{'code': p['code'], 'name': p.get('name', p['code'])} for p in cfg.get('portfolio', [])],
           'watchlist': []}
    for w in _get_watchlist():
        if isinstance(w, dict):
            res['watchlist'].append({'code': w['code'], 'name': w.get('name', w['code'])})
        else:
            res['watchlist'].append({'code': w, 'name': w})
    attach_index_events(res, verbose=True)
    print(json.dumps(res['index_events'], ensure_ascii=False, indent=1))
