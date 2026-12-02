#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""期权IV序列 (从option-tracker每日快照自算ATM IV, QVIX已断更弃用)

数据源: ~/projects/option-tracker/data/option_chain_*_YYYYMMDD_HHMMSS.json
  (fetch_chain_sina.py每日cron留档: 588000 → option_chain_YYYYMMDD_HHMMSS.json,
   510050 → option_chain_510050_YYYYMMDD_HHMMSS.json; 盘口bid/ask完整)

计算口径:
  - ATM IV: 每个到期月取最接近ETF现价的行权价, call/put mid价((bid+ask)/2),
    BSM二分法反解 (r=2%); mid≤内在价值或≤0.0001视为无效跳过
  - term_slope: 近月ATM IV − 次远月ATM IV (>+2=倒挂, 短期事件定价)
  - PCR: 当月 put成交量合计/call成交量合计 (粗略, volume_oi字段实为成交量)
  - 每日取时间戳最接近15:00的一份快照

输出: cache/market_extras/iv_history.json
  {code: {YYYY-MM-DD: {atm_iv, atm_strike, months:{exp:{call_iv,put_iv}},
                       term_slope, pcr, etf_price, snapshot}}}

用法:
    python3 analysis/iv_series.py            # 全量重扫快照目录(幂等)
    from analysis.iv_series import load_iv_history
"""
import os, sys, json, math, glob, re
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_DIR = os.path.expanduser('~/projects/option-tracker/data')
OUT_FILE = os.path.join(_ROOT, 'cache', 'market_extras', 'iv_history.json')
R = 0.02
# 快照文件: option_chain_20261130_150045.json(588000) / option_chain_510050_20261130_150045.json
_SNAP_RE = re.compile(r'^option_chain_(?:(\d{6})_)?(\d{8})_(\d{6})\.json$')


def bsm_iv(price, S, K, T, is_call=True, r=R):
    """BSM二分法反解IV; 无解返回None"""
    if price is None or price <= 0 or S <= 0 or K <= 0 or T <= 0:
        return None
    intrinsic = max(S - K, 0) if is_call else max(K - S, 0)
    if price < intrinsic - 1e-6:
        return None
    lo, hi = 0.001, 5.0

    def bs(vol):
        d1 = (math.log(S / K) + (r + vol * vol / 2) * T) / (vol * math.sqrt(T))
        d2 = d1 - vol * math.sqrt(T)
        n1 = 0.5 * (1 + math.erf(d1 / math.sqrt(2)))
        n2 = 0.5 * (1 + math.erf(d2 / math.sqrt(2)))
        if is_call:
            return S * n1 - K * math.exp(-r * T) * n2
        return K * math.exp(-r * T) * (1 - n2) - S * (1 - n1)

    if bs(hi) < price:      # IV超上限
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if bs(mid) < price:
            lo = mid
        else:
            hi = mid
    iv = (lo + hi) / 2
    return round(iv * 100, 2) if 0.001 < iv < 5 else None


def _mid(q):
    bid, ask = q.get('bid'), q.get('ask')
    if bid and ask and bid > 0 and ask > 0:
        return (bid + ask) / 2
    last = q.get('last')
    return last if last and last > 0 else None


def calc_snapshot(path):
    """单份快照 → {etf_price, timestamp, months:{exp:{call_iv,put_iv,strike}},
                   atm_iv, atm_strike, term_slope, pcr}"""
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        return None
    S = d.get('etf_price')
    ts = d.get('timestamp')
    contracts = d.get('contracts') or {}
    if not S or not ts or not contracts:
        return None
    try:
        ts_dt = datetime.strptime(ts, '%Y-%m-%d %H:%M:%S')
    except Exception:
        return None
    out_months = {}
    for exp in sorted(contracts):
        c = contracts[exp].get('calls') or {}
        p = contracts[exp].get('puts') or {}
        if not c:
            continue
        T = (datetime.strptime(exp, '%Y-%m-%d') - ts_dt).days / 365
        if T <= 0:
            continue
        strikes = sorted(float(k) for k in c)
        atm = min(strikes, key=lambda k: abs(k - S))
        cq = c.get(str(atm)) or {}
        pq = p.get(str(atm)) or {}
        cm, pm = _mid(cq), _mid(pq)
        civ = bsm_iv(cm, S, atm, T, True) if cm else None
        piv = bsm_iv(pm, S, atm, T, False) if pm else None
        # 当月PCR (成交量)
        cvol = sum((q.get('volume_oi') or 0) for q in c.values())
        pvol = sum((q.get('volume_oi') or 0) for q in p.values())
        out_months[exp] = {'call_iv': civ, 'put_iv': piv, 'atm_strike': atm,
                           'days': round(T * 365),
                           'call_vol': cvol, 'put_vol': pvol,
                           'pcr': round(pvol / cvol, 3) if cvol > 0 else None}
    if not out_months:
        return None
    exps = sorted(out_months)

    def _eff_iv(e):
        return out_months[e]['call_iv'] or out_months[e]['put_iv']

    # 跟踪月选择: 剩余天数≥MIN_DAYS的最近月(防到期周T趋0的IV伪影);
    # 全部近到期时放宽到FALLBACK_DAYS(换月过渡期); 再不行取最远月
    MIN_DAYS, FALLBACK_DAYS = 20, 8
    track_exp = None
    for e in exps:
        if out_months[e]['days'] >= MIN_DAYS and _eff_iv(e) is not None:
            track_exp = e
            break
    if track_exp is None:
        for e in exps:
            if out_months[e]['days'] >= FALLBACK_DAYS and _eff_iv(e) is not None:
                track_exp = e
                break
    if track_exp is None:
        for e in exps:
            if _eff_iv(e) is not None:
                track_exp = e
                break
    if track_exp is None:
        return None
    m0 = out_months[track_exp]
    atm_iv = _eff_iv(track_exp)
    # 期限结构斜率: 跟踪月 − 其后最近月
    term_slope = None
    later = [e for e in exps if e > track_exp and _eff_iv(e) is not None]
    if later:
        v1 = _eff_iv(later[0])
        term_slope = round(atm_iv - v1, 2) if atm_iv is not None and v1 is not None else None
    return {'etf_price': S, 'timestamp': ts, 'atm_iv': atm_iv,
            'atm_exp': track_exp, 'atm_strike': m0['atm_strike'],
            'term_slope': term_slope, 'pcr': m0['pcr'],
            'months': {e: {k: v for k, v in out_months[e].items()}
                       for e in exps}}


def rebuild(verbose=True):
    """全量重扫快照目录 → iv_history.json"""
    files = glob.glob(os.path.join(SNAP_DIR, 'option_chain_*.json'))
    per_code = {}   # code -> {date -> (dist_to_1500, path)}
    for fp in files:
        m = _SNAP_RE.match(os.path.basename(fp))
        if not m:
            continue
        code, d8, t6 = m.group(1) or '588000', m.group(2), m.group(3)
        try:
            hh = int(t6[:2])
        except ValueError:
            continue
        dist = abs((hh * 60 + int(t6[2:4])) - 15 * 60)
        dstr = f'{d8[:4]}-{d8[4:6]}-{d8[6:]}'
        cur = per_code.setdefault(code, {})
        if dstr not in cur or dist < cur[dstr][0]:
            cur[dstr] = (dist, fp)
    hist = {}
    for code, days in per_code.items():
        hist[code] = {}
        for dstr in sorted(days):
            res = calc_snapshot(days[dstr][1])
            if res:
                res['snapshot'] = os.path.basename(days[dstr][1])
                hist[code][dstr] = res
    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(hist, f, ensure_ascii=False, indent=1, sort_keys=True)
    if verbose:
        for code, days in hist.items():
            ks = sorted(days)
            ivs = [days[k]['atm_iv'] for k in ks if days[k].get('atm_iv')]
            print(f'  {code}: {len(ks)}日 ({ks[0]}~{ks[-1]}), '
                  f'ATM IV {min(ivs):.1f}~{max(ivs):.1f}, 最新={days[ks[-1]]["atm_iv"]}')
        print(f'  → {OUT_FILE}')
    return hist


def load_iv_history():
    if os.path.exists(OUT_FILE):
        try:
            with open(OUT_FILE, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


if __name__ == '__main__':
    rebuild()
