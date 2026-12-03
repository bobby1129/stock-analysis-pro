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
# 000698科创100纳入: 调出科创50的票常顺延进科创100(九号689009案例), 须双向追踪
INDICES = {
    '000688': '科创50',
    '000698': '科创100',
    '000300': '沪深300',
    '000016': '上证50',
    '000905': '中证500',
}

# 中证官方样本文件 (skill index-etf-weight-analysis 配方1/1b, 2026-12-02验证)
# 当前样本: 生效日才更新; 拟生效样本: 调样公告即可查, 含"生效日期"列 → 提前预警+确定结果
_CSINDEX_CUR = ('https://oss-ch.csindex.com.cn/static/html/csindex/public/'
                'uploads/file/autofile/cons/{code}cons.xls')
_CSINDEX_PEND = 'https://oss-ch.csindex.com.cn//nicons/consFile/{code}cons.xls'

_PROXIES = {"http": "http://127.0.0.1:10809", "https": "http://127.0.0.1:10809"}
# RSS扫描: 只负责diff通道覆盖不到的非指数名单事件(港股通/风险警示/立案/退市)。
# 指数调样已由通道1中证官方拟生效样本权威判定, 不再走RSS(避免新闻标题噪音+重复)。
_RSS_KEYWORDS = '港股通 OR "ST" OR 风险警示 OR 立案 OR 退市 OR 摘牌'
_RSS_DAYS = 7
# 标题采信强关键词
_TITLE_KEYWORDS = ('港股通', 'ST', '立案', '退市', '摘牌', '风险警示', '摘帽', '沪股通', '深股通')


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


# ── 通道1: 中证官方"拟生效样本"权威diff ──
# 2026-12-02重构(用户要求"实际结果+时间", 非新闻标题):
# 直接拉中证官网当前样本+拟生效样本, diff得出确定的调入/调出名单+生效日。
# 拟生效文件在调样公告日即可查(领先生效约2周), 是权威预警源, 不靠新闻标题/LLM猜。

def _csindex_load(url):
    """拉中证样本xls → ({code: name}, 生效日str|None)。失败返回({},{})空。"""
    import io
    import pandas as pd
    try:
        r = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
        df = pd.read_excel(io.BytesIO(r.content))
    except Exception:
        return {}, None
    cc = [c for c in df.columns if '成份券代码' in str(c) or '成分券代码' in str(c)]
    cn = [c for c in df.columns if '成份券名称' in str(c) or '成分券名称' in str(c)]
    if not cc or not cn:
        return {}, None
    cm = {str(x[cc[0]]).zfill(6): x[cn[0]] for _, x in df.iterrows()}
    eff = None
    ec = [c for c in df.columns if '生效' in str(c)]
    if ec:
        vals = df[ec[0]].dropna()
        if len(vals):
            eff = str(vals.iloc[0])   # 形如 20261214
    return cm, eff


def diff_constituents(held, verbose=False):
    """中证官方当前样本 vs 拟生效样本 diff。返回持仓/自选命中的确定调样事件。

    事件含 action(调入/调出), index, eff_date(生效日YYYY-MM-DD), text(结果型描述)。
    调出的票同时查是否被调入其他指数(九号案例: 科创50调出+科创100调入), 在text标注净影响。
    """
    held_set = set(held)
    events = []
    # 先收集所有指数的拟生效diff, 用于"调出后是否调入他指数"交叉标注
    removed_map = {}   # code -> [(index, eff)]
    added_map = {}     # code -> [(index, eff)]
    pending = {}       # code(指数) -> (cur_map, pend_map, eff)
    for icode, iname in INDICES.items():
        cur, _ = _csindex_load(_CSINDEX_CUR.format(code=icode))
        pend, eff = _csindex_load(_CSINDEX_PEND.format(code=icode))
        if not cur or not pend:
            if verbose:
                print(f'  [index_events] {iname}({icode})样本拉取失败/空, 跳过', file=sys.stderr)
            continue
        pending[icode] = (cur, pend, eff, iname)
        eff_fmt = _fmt_eff(eff)
        for c in set(cur) - set(pend):
            removed_map.setdefault(c, []).append((iname, eff_fmt))
        for c in set(pend) - set(cur):
            added_map.setdefault(c, []).append((iname, eff_fmt))
    # 只对持仓/自选命中的产出事件
    for c in sorted(held_set & (set(removed_map) | set(added_map))):
        name = held[c]
        outs = removed_map.get(c, [])
        ins = added_map.get(c, [])
        # 调出 (含"是否调入他指数"净影响标注)
        for iname, eff_fmt in outs:
            reentry = [f'{i}' for i, e in ins]
            if reentry:
                txt = (f'{name}({c}) 调出{iname}，同期调入{"、".join(reentry)}'
                       f'，{eff_fmt}生效——指数间平移，被动资金净抛压有限')
                action, level = '指数调样', 'warn'
            else:
                txt = (f'⚠ {name}({c}) 被调出{iname}，{eff_fmt}生效'
                       f'——跟踪该指数的被动资金须在生效日卖出，注意抛压')
                action, level = '调出', 'alert'
            events.append({'channel': 'diff', 'level': level, 'code': c, 'name': name,
                           'index': iname, 'direction': 'out', 'eff_date': eff_fmt,
                           'action': action, 'summary': txt, 'text': txt})
        # 纯调入 (未被任何指数调出)
        if not outs:
            for iname, eff_fmt in ins:
                txt = f'{name}({c}) 调入{iname}，{eff_fmt}生效——被动资金须买入建仓'
                events.append({'channel': 'diff', 'level': 'info', 'code': c, 'name': name,
                               'index': iname, 'direction': 'in', 'eff_date': eff_fmt,
                               'action': '调入', 'summary': txt, 'text': txt})
        if verbose:
            print(f'  [index_events] {name}({c}) 调出{[i for i,_ in outs]} 调入{[i for i,_ in ins]}', file=sys.stderr)
    # 快照落盘(供后续历史追溯, 不再依赖快照diff——拟生效文件已直接给出结果)
    os.makedirs(SNAP_DIR, exist_ok=True)
    for icode, (cur, pend, eff, iname) in pending.items():
        _save_json(os.path.join(SNAP_DIR, f'{icode}.json'),
                   {'index_code': icode, 'index_name': iname, 'eff': eff,
                    'fetched_at': datetime.now().isoformat(), 'members': cur})
    return events


def _fmt_eff(eff):
    """20261214 → 2026-12-14; 解析失败原样返回。"""
    s = str(eff or '')
    if len(s) == 8 and s.isdigit():
        return f'{s[:4]}-{s[4:6]}-{s[6:]}'
    return s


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
            # 采信规则(2026-12-02二次校准): 标题须含强关键词(港股通/ST/立案/退市类),
            # 且含 股票名/代码。只有名/码没关键词=普通股评(柯力传感误报);
            # 只有关键词没名/码=他司新闻串扰(*ST东智误报)。指数调样不走RSS(由通道1权威判定)。
            if not any(k in title for k in _TITLE_KEYWORDS):
                continue
            if not ((name in title) or (code in title)):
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


# ── RSS事件LLM归纳: 标题→实际情况 (2026-12-02, 用户纠正: banner不应只列新闻标题) ──

def _summarize_rss_events(events, verbose=False):
    """对RSS通道事件做LLM归纳: 判定是否真为名单类事件, 并总结实际情况(纳入/剔除/风险+事实)。
    输出字段: action(调入/调出/风险警示/其他名单事件/无关), summary(一句话实际情况), relevant。
    无关事件直接剔除(比标题关键词规则更准, 解决误报)。LLM失败降级: 保留原事件仅标题展示。"""
    rss = [e for e in events if e.get('channel') == 'rss']
    if not rss:
        return events
    try:
        from analysis.llm_interpret import _call_llm_json
    except Exception:
        return events
    lines = []
    for k, e in enumerate(rss):
        lines.append(f'{k}. 股票: {e.get("name")}({e.get("code")}) | 新闻标题({e.get("date")}): {e.get("title")}')
    prompt = (
        "你是A股风险/名单类事件核查员。以下是针对某只持仓/自选股抓到的新闻标题。逐条判断:\n"
        "该标题是否真实报道了这只股票的【港股通标的调入调出 / ST或风险警示或摘帽 / 立案调查 / 退市或摘牌】?\n"
        "(指数成分调样由另一权威通道处理, 这里不判)\n"
        "判定原则(红线: 宁可多报不可漏):\n"
        "①标题主体必须是这只股票本身; 他司个股新闻/行业综述/普通股评=无关;\n"
        "②summary客观提取标题里的实际事实(谁被怎样、涉及什么名单), 严禁编造标题没有的细节(日期/金额等)。\n\n"
        + "\n".join(lines) + "\n\n"
        '对每条输出JSON数组, 元素: {"k": 序号, "relevant": true/false, '
        '"action": "港股通调入|港股通调出|风险警示|立案调查|退市风险|其他名单事件|无关", '
        '"summary": "客观陈述实际情况, 不超过50字"}'
    )
    try:
        arr = _call_llm_json(prompt, max_tokens=1500)
        if not isinstance(arr, list):
            return events
        verdicts = {}
        for x in arr:
            if isinstance(x, dict) and x.get('k') is not None:
                try:
                    verdicts[int(x['k'])] = x
                except (TypeError, ValueError):
                    pass
    except Exception as e:
        if verbose:
            print(f'  [index_events] LLM归纳失败(降级保留原标题): {e}', file=sys.stderr)
        return events
    kept = [e for e in events if e.get('channel') != 'rss']
    for k, e in enumerate(rss):
        v = verdicts.get(k)
        if v is None:
            e2 = dict(e)
            e2['summary'] = e.get('title')
            e2['action'] = '其他名单事件'
            kept.append(e2)
            continue
        if not v.get('relevant'):
            if verbose:
                print(f'  [index_events] LLM剔除误报: {e.get("name")} | {e.get("title")}', file=sys.stderr)
            continue
        e2 = dict(e)
        e2['action'] = v.get('action') or '其他名单事件'
        e2['summary'] = v.get('summary') or e.get('title')
        kept.append(e2)
        if verbose:
            print(f'  [index_events] LLM归纳: {e.get("name")} [{e2["action"]}] {e2["summary"]}', file=sys.stderr)
    return kept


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
            # LLM归纳: 标题→实际情况(纳入/剔除/风险), 剔除误报 (2026-12-02)
            try:
                events = _summarize_rss_events(events, verbose)
            except Exception as e:
                if verbose:
                    print(f'  [index_events] LLM归纳失败(保留原标题): {e}', file=sys.stderr)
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
