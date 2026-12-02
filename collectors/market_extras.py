#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场温度计二期数据采集器 (两融/基差/ETF份额/两市成交额)

数据源 (2026-11-30 全部打印验证, 详见 MARKET_REGIME_DESIGN.md §一):
  - 两市成交额: 同花顺指数日K d.10jqka.com.cn/v4/line/hs_1A0001(上证)+hs_399001(深成指)/01/<year>.js
    (hexin-v, 与ths_board_hist同法; 11-30对照review_history落盘23237.44亿完全一致)
    ⚠严禁用新浪K线volume冒充成交额(AGENTS.md红线)
  - 两融余额(全市场,亿元): akshare stock_margin_account_info, T+1滞后属正常
  - 股指期货基差: 期货 akshare futures_zh_daily_sina('IF0') + 现货 腾讯指数K
    web.ifzq.gtimg.cn kline sh000300 (东财index_zh_a_hist超时弃用)
  - ETF份额: 上交所 fund_etf_scale_sse(date=YYYYMMDD) 可按日回填;
    深交所 fund_etf_scale_szse() 无date参数只能当日(自然沉淀)

缓存(均git不提交):
  cache/market_extras/history.json      date(YYYY-MM-DD) -> {amount, margin, basis, etf_shares...}
  cache/market_extras/YYYYMMDD.json    当日原始落盘

用法:
    python3 collectors/market_extras.py --backfill 60   # 回填60交易日
    python3 collectors/market_extras.py                 # 采集当日
    from collectors.market_extras import load_history
"""
import os, sys, json, re, time, argparse, traceback
from datetime import datetime, date
for k in ['HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy']:
    os.environ.pop(k, None)
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(_ROOT, 'cache', 'market_extras')
HISTORY_FILE = os.path.join(CACHE_DIR, 'history.json')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
SSE_ETF_CODES = ['510050', '510300', '510500', '588000']   # 沪市(可回填)
SZSE_ETF_CODES = ['159915', '159919']                        # 深市(仅当日, 自然沉淀)


# ---------- 通用 ----------

def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_history(hist):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = HISTORY_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(hist, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, HISTORY_FILE)


def _merge(hist, d, key, value):
    """hist[d][key]=value (None不覆盖已有值)"""
    if value is None:
        return
    hist.setdefault(d, {})[key] = value


# ---------- 两市成交额 (THS指数日K) ----------

def fetch_market_amount(days=80, verbose=True):
    """{YYYY-MM-DD: 两市成交额(亿)} 最近days个交易日。跨年自动拉两年。"""
    sys.path.insert(0, _ROOT)
    from collectors.ths_board_hist import _gen_v_cookie
    v = _gen_v_cookie()
    years = sorted({datetime.now().year, datetime.now().year - 1})
    per_index = {}
    for code in ['hs_1A0001', 'hs_399001']:
        rows = []
        for y in years:
            url = f'https://d.10jqka.com.cn/v4/line/{code}/01/{y}.js'
            headers = {'User-Agent': UA, 'Referer': 'https://www.10jqka.com.cn/',
                       'Cookie': f'v={v}'}
            # 2026-12-02实测: 该接口偶发502(无data字段), 重试3次可恢复
            text = ''
            for _attempt in range(3):
                try:
                    r = requests.get(url, headers=headers, timeout=15)
                    if r.status_code == 200 and '"data":"' in r.text:
                        text = r.text
                        break
                except requests.RequestException:
                    pass
                time.sleep(2)
            i = text.find('"data":"')
            if i < 0:
                if verbose:
                    print(f'  [warn] {code} {y} 无data字段')
                continue
            seg = text[i + 8:]
            seg = seg[:seg.find('"')]
            for row in seg.split(';'):
                f = row.split(',')
                if len(f) >= 7 and re.match(r'^\d{8}$', f[0]):
                    try:
                        amt = float(f[6])
                    except ValueError:
                        continue
                    if amt > 0:
                        dstr = f'{f[0][:4]}-{f[0][4:6]}-{f[0][6:]}'
                        rows.append((dstr, amt / 1e8))  # 元→亿
        per_index[code] = dict(rows)
    sh, sz = per_index['hs_1A0001'], per_index['hs_399001']
    out = {}
    for d in sorted(set(sh) & set(sz))[-days:]:
        out[d] = round(sh[d] + sz[d], 2)
    if verbose and out:
        last = sorted(out)[-1]
        print(f'  成交额: {len(out)}日, 最新 {last}={out[last]}亿')
    return out


# ---------- 两融 ----------

def fetch_margin_history(days=80, verbose=True):
    """{YYYY-MM-DD: 融资余额(亿)} 全市场口径, T+1滞后"""
    import akshare as ak
    df = ak.stock_margin_account_info()
    out = {}
    for _, row in df.tail(days + 10).iterrows():
        try:
            d = str(row['日期'])[:10]
            out[d] = round(float(row['融资余额']), 1)
        except Exception:
            continue
    out = dict(sorted(out.items())[-days:])
    if verbose and out:
        last = sorted(out)[-1]
        print(f'  两融: {len(out)}日, 最新 {last}={out[last]}亿')
    return out


# ---------- 股指期货基差 ----------

def fetch_basis_history(days=80, verbose=True):
    """{YYYY-MM-DD: {fut, spot, basis, basis_pct}} IF0主力 vs 沪深300现货"""
    import akshare as ak
    fut = ak.futures_zh_daily_sina(symbol='IF0')
    fut_map = {}
    for _, row in fut.tail(days + 20).iterrows():
        try:
            fut_map[str(row['date'])[:10]] = float(row['close'])
        except Exception:
            continue
    # 现货: 腾讯指数日K (东财当日超时弃用)
    url = ('https://web.ifzq.gtimg.cn/appstock/app/kline/kline'
           f'?param=sh000300,day,,,{days + 20},')
    r = requests.get(url, headers={'User-Agent': UA}, timeout=15)
    node = r.json()['data']['sh000300']
    key = [k for k in node if 'day' in k][0]
    spot_map = {}
    for row in node[key]:
        try:
            spot_map[row[0]] = float(row[2])   # [date,open,close,high,low,vol]
        except Exception:
            continue
    out = {}
    for d in sorted(set(fut_map) & set(spot_map))[-days:]:
        f_, s_ = fut_map[d], spot_map[d]
        out[d] = {'fut': f_, 'spot': s_, 'basis': round(f_ - s_, 2),
                  'basis_pct': round((f_ - s_) / s_ * 100, 3)}
    if verbose and out:
        last = sorted(out)[-1]
        print(f"  基差: {len(out)}日, 最新 {last} basis={out[last]['basis']} "
              f"({out[last]['basis_pct']}%)")
    return out


# ---------- ETF份额 ----------

def fetch_etf_shares_sse(d, verbose=True):
    """上交所指定日期 {code: 份额(亿份)}; 失败返回{}"""
    import akshare as ak
    try:
        df = ak.fund_etf_scale_sse(date=d.replace('-', ''))
        out = {}
        for code in SSE_ETF_CODES:
            sub = df[df['基金代码'].astype(str) == code]
            if len(sub):
                out[code] = round(float(sub.iloc[0]['基金份额']) / 1e8, 3)
        if verbose and out:
            print(f'  ETF份额(SSE) {d}: ' +
                  ' '.join(f'{k}={v}亿份' for k, v in out.items()))
        return out
    except Exception as e:
        if verbose:
            print(f'  [warn] ETF份额SSE {d}: {e}')
        return {}


def fetch_etf_shares_szse(verbose=True):
    """深交所当日 {code: 份额(亿份)} (接口无date参数, 只能当日)"""
    import akshare as ak
    try:
        df = ak.fund_etf_scale_szse()
        out = {}
        for code in SZSE_ETF_CODES:
            sub = df[df['证券代码'].astype(str).str.zfill(6) == code] \
                if '证券代码' in df.columns else df.iloc[0:0]
            if len(sub):
                col = [c for c in df.columns if '份额' in c][0]
                out[code] = round(float(sub.iloc[0][col]) / 1e8, 3)
        if verbose:
            print(f'  ETF份额(SZSE) 当日: {out if out else "无"}')
        return out
    except Exception as e:
        if verbose:
            print(f'  [warn] ETF份额SZSE: {e}')
        return {}


# ---------- 回填 / 当日采集 ----------

def backfill(days=60, verbose=True):
    """幂等回填成交额/两融/基差/ETF份额 → history.json"""
    hist = load_history()
    if verbose:
        print(f'[backfill] 目标{days}交易日')

    try:
        amts = fetch_market_amount(days, verbose)
        for d, v in amts.items():
            _merge(hist, d, 'amount', v)
    except Exception as e:
        print(f'  [fail] 成交额: {e}')
        if verbose:
            traceback.print_exc()

    try:
        margins = fetch_margin_history(days, verbose)
        for d, v in margins.items():
            _merge(hist, d, 'margin_balance', v)
    except Exception as e:
        print(f'  [fail] 两融: {e}')

    try:
        basis = fetch_basis_history(days, verbose)
        for d, v in basis.items():
            _merge(hist, d, 'basis', v)
    except Exception as e:
        print(f'  [fail] 基差: {e}')

    # ETF份额: 找有amount的最近days个交易日, 缺份额的回填(SSE)
    dates = [d for d in sorted(hist) if hist[d].get('amount')][-days:]
    todo = [d for d in dates if not hist[d].get('etf_shares_sse')]
    if verbose:
        print(f'  ETF份额待回填: {len(todo)}日')
    import time as _t
    for d in todo:
        shares = fetch_etf_shares_sse(d, verbose=False)
        if shares:
            _merge(hist, d, 'etf_shares_sse', shares)
        _t.sleep(0.5)
    filled = sum(1 for d in todo if hist.get(d, {}).get('etf_shares_sse'))
    if verbose:
        print(f'  ETF份额回填成功 {filled}/{len(todo)}')

    # 当日深市份额(仅当日有意义)
    today = date.today().isoformat()
    if today in hist or any(d == today for d in hist):
        sz = fetch_etf_shares_szse(verbose)
        if sz:
            _merge(hist, today, 'etf_shares_szse', sz)

    _save_history(hist)
    if verbose:
        print(f'[backfill] 完成, history共{len(hist)}日 → {HISTORY_FILE}')
    return hist


def fetch_today(verbose=True):
    """当日增量采集(幂等): 全部指标 + 落盘当日原始json"""
    hist = load_history()
    raw = {}
    try:
        amts = fetch_market_amount(5, verbose)
        for d, v in amts.items():
            _merge(hist, d, 'amount', v)
        raw['amount'] = amts
    except Exception as e:
        print(f'  [fail] 成交额: {e}')
    try:
        margins = fetch_margin_history(5, verbose)
        for d, v in margins.items():
            _merge(hist, d, 'margin_balance', v)
        raw['margin'] = margins
    except Exception as e:
        print(f'  [fail] 两融: {e}')
    try:
        basis = fetch_basis_history(5, verbose)
        for d, v in basis.items():
            _merge(hist, d, 'basis', v)
        raw['basis'] = basis
    except Exception as e:
        print(f'  [fail] 基差: {e}')
    today = date.today().isoformat()
    sse = fetch_etf_shares_sse(today, verbose)
    if sse:
        _merge(hist, today, 'etf_shares_sse', sse)
        raw['etf_shares_sse'] = sse
    sz = fetch_etf_shares_szse(verbose)
    if sz:
        _merge(hist, today, 'etf_shares_szse', sz)
        raw['etf_shares_szse'] = sz
    _save_history(hist)
    os.makedirs(CACHE_DIR, exist_ok=True)
    dayfile = os.path.join(CACHE_DIR, today.replace('-', '') + '.json')
    with open(dayfile, 'w', encoding='utf-8') as f:
        json.dump({'date': today, 'fetched_at': datetime.now().isoformat(),
                   **raw}, f, ensure_ascii=False, indent=1)
    if verbose:
        print(f'[today] 落盘 {dayfile}')
    return hist


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--backfill', type=int, default=0, metavar='DAYS')
    args = ap.parse_args()
    if args.backfill:
        backfill(args.backfill)
    else:
        fetch_today()
