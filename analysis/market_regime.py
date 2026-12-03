#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场温度计·状态切换检测器 (纯规则, 无LLM, 零token)

设计: MARKET_REGIME_DESIGN.md §三
输入三路数据合并成日序列:
  1. cache/review_history/YYYYMMDD.json  sentiment (宽度/涨跌停/连板/指数/成交额)
  2. cache/market_extras/history.json    (成交额回填/两融/基差/ETF份额)
  3. cache/market_extras/iv_history.json (自算ATM IV/期限斜率/PCR, analysis/iv_series.py生成)

8信号族: 量能台阶/量价形态翻转/宽度/涨跌停生态/IV/两融/基差/ETF份额
共振剧本: 底部点火/恐慌宣泄/顶部亢奋/阴跌失血/多信号切换

跨天状态(量能台阶确认、失血计数)由调用方持有 state dict 传入传出:
  state = {'vol_step_pending': {'dir':'up','first_date':...}|None,
           'bleed_days': int, 'recent_playbook': ...}

用法:
    from analysis.market_regime import build_series, detect_day
    rows = build_series()
    result, state = detect_day(rows, len(rows)-1, state)
"""
import os, sys, json, glob
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVIEW_DIR = os.path.join(_ROOT, 'cache', 'review_history')
EXTRAS_FILE = os.path.join(_ROOT, 'cache', 'market_extras', 'history.json')
IV_FILE = os.path.join(_ROOT, 'cache', 'market_extras', 'iv_history.json')

IV_CODE = '588000'   # 主IV标的: 科创50ETF(用户主战场); 510050备用

# ================= 阈值常量区 (回放校准后固化) =================
TH = {
    # 量能台阶
    'step_box_days': 20,          # 箱体回看窗口
    'step_ratio_5d': 1.3,         # 上台阶需≥1.3×5日均量
    'step_confirm_days': 2,       # 连续N日站稳=确认
    'vol_active_ratio': 1.1,      # 放量=≥1.1×5日均量 (四象限用)
    'vol_shrink_ratio': 0.9,      # 缩量=<0.9×5日均量
    # 宽度
    'breadth_flip': 2500,         # 上涨家数单日摆动阈值
    'bleed_down_days': 3,         # 失血: 连续N日
    'bleed_down_count': 3000,     # 失血: 下跌家数阈值
    'panic_up_count': 1000,       # 极端恐慌: 上涨家数<
    'euphoria_up_count': 4500,    # 亢奋: 上涨家数>
    # 涨跌停生态
    'limit_up_euphoria': 150,     # 涨停>此值=亢奋扩散
    'limit_down_acc_l1': (10, 20),  # 跌停加速度: 前日<L1[0]且当日>L1[1]
    'limit_down_acc_l2': (30, 50),
    'lianban_drop': 3,            # 最高连板单日掉≥N级=情绪退潮
    'panic_limit_down': 50,       # 恐慌宣泄跌停阈值
    # IV
    'iv_jump': 5.0,               # 单日跳升(点)
    'iv_drop_fast': -4.0,         # 高位快速回落(点/日)
    'iv_pct_high': 90,            # N日分位高位
    'iv_pct_window': 40,          # 分位窗口(样本不足自动缩短)
    'iv_min_days': 20,            # IV跟踪月最少剩余天数(防末日T趋0伪影)
    'iv_fallback_days': 8,        # 所有月都近到期时放宽到8天(换月前过渡)
    'term_inversion': 2.0,        # 斜率倒挂: 近月−次远月>+2 (须配合基线异常)
    'term_z_window': 15,          # 期限斜率基线窗口(日)
    'term_z_alert': 2.5,          # 斜率偏离自身基线的倍数(std)
    # 两融
    'margin_flip_days': 3,        # 连续N日同向后翻转
    'margin_crash': -200,         # 单日降幅(亿)
    # 基差
    'basis_deepen': -0.5,         # 贴水单日加深(pct变化)
    'basis_converge_ratio': 0.6,  # 贴水收敛比例
    # ETF份额
    'etf_inflow_pct': 5.0,        # 沪市四大宽基合计份额单日净增% (持续申赎期2%噪音太多, 收紧)
    'etf_inflow_abs': 50.0,       # 且绝对变动≥N亿份
    # 共振
    'resonance_min_families': 3,  # 多信号切换最少族数
}


# ================= 数据装载 =================

def _load_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def build_series(verbose=False):
    """合并三路数据 → 按日期升序的row列表"""
    rows = {}

    def _row(d):
        return rows.setdefault(d, {'date': d})

    # 1. review_history sentiment
    for fp in sorted(glob.glob(os.path.join(REVIEW_DIR, '2026*.json'))):
        base = os.path.basename(fp)
        if not base[:8].isdigit():      # 跳过 llm_cache/verify_cache/extreme_cache等
            continue
        try:
            d = json.load(open(fp, encoding='utf-8'))
        except Exception:
            continue
        s = d.get('sentiment') or {}
        if not s:
            continue
        date = d.get('date') or f'{base[:4]}-{base[4:6]}-{base[6:8]}'
        r = _row(date)
        r.update({
            'up': s.get('up_count'), 'down': s.get('down_count'),
            'limit_up': s.get('limit_up'), 'limit_down': s.get('limit_down'),
            'lianban': s.get('max_lianban'),
            'amount_rh': s.get('total_amount'),
            'cycle_phase': s.get('cycle_phase'),
            'sh_pct': (s.get('indices') or {}).get('sh000001', {}).get('pct'),
            'sh_close': (s.get('indices') or {}).get('sh000001', {}).get('close'),
            'cyb_pct': (s.get('indices') or {}).get('sz399006', {}).get('pct'),
        })

    # 2. market_extras history (成交额/两融/基差/ETF份额)
    extras = _load_json(EXTRAS_FILE)
    for date, v in extras.items():
        r = _row(date)
        r['amount'] = v.get('amount')
        r['margin'] = v.get('margin_balance')
        b = v.get('basis') or {}
        r['basis_pct'] = b.get('basis_pct')
        r['basis'] = b.get('basis')
        sh = v.get('etf_shares_sse') or {}
        sz = v.get('etf_shares_szse') or {}
        if sh:
            r['etf_shares'] = sum(sh.values())
            r['etf_shares_detail'] = sh
        if sz:
            r['etf_shares'] = r.get('etf_shares', 0) + sum(sz.values())

    # 成交额口径: review_history优先(新浪实时指数, 当日收盘后即终版准确);
    # market_extras(THS指数K线)仅作历史日兜底——THS当日K线可能未终版偏低
    # (2026-12-02实测: 18:30 fetch_today抓到17439亿, 终版18182亿, 差743亿)
    for date, r in rows.items():
        if r.get('amount_rh') is not None:
            r['amount'] = r['amount_rh']

    # 3. IV
    iv_hist = _load_json(IV_FILE)
    ivc = iv_hist.get(IV_CODE) or {}
    for date, v in ivc.items():
        r = _row(date)
        r['iv'] = v.get('atm_iv')
        r['iv_exp'] = v.get('atm_exp')
        r['iv_term_slope'] = v.get('term_slope')
        r['pcr'] = v.get('pcr')
        months = v.get('months') or {}
        r['iv_months'] = {e: (m.get('call_iv') or m.get('put_iv'))
                          for e, m in months.items()}
        r['iv_near_days'] = (months.get(v.get('atm_exp')) or {}).get('days')
    iv50 = iv_hist.get('510050') or {}
    for date, v in iv50.items():
        _row(date).setdefault('iv_50', v.get('atm_iv'))

    out = [rows[d] for d in sorted(rows)]
    # 只保留有任何核心指标的日
    out = [r for r in out if r.get('amount') or r.get('up') is not None]
    if verbose:
        print(f'[series] {len(out)}日: {out[0]["date"]} ~ {out[-1]["date"]}')
        cov = {}
        for k in ['amount', 'up', 'iv', 'margin', 'basis_pct', 'etf_shares']:
            cov[k] = sum(1 for r in out if r.get(k) is not None)
        print(f'[series] 覆盖: {cov}')
    return out


# ================= 工具 =================

def _prev_vals(rows, i, key, n, exclude_today=True):
    """取rows[i]之前(不含)最近n个非None值, 返回(旧→新)"""
    out = []
    j = i - 1 if exclude_today else i
    while j >= 0 and len(out) < n:
        v = rows[j].get(key)
        if v is not None:
            out.append(v)
        j -= 1
    return list(reversed(out))


def _ma(rows, i, key, n):
    vals = _prev_vals(rows, i, key, n - 1)
    cur = rows[i].get(key)
    if cur is None:
        return None
    vals = vals + [cur]
    return sum(vals) / len(vals) if len(vals) >= max(2, n // 2) else None


def _sig(family, name, level, detail, value=None):
    return {'family': family, 'name': name, 'level': level,
            'detail': detail, 'value': value}


def _pctile(vals, v):
    if not vals or v is None:
        return None
    below = sum(1 for x in vals if x <= v)
    return round(below / len(vals) * 100, 1)


# ================= 各信号族检测 =================

def detect_volume_step(rows, i, state):
    """1. 量能台阶: 突破20日箱体 + 1.3×5日均量; 跨天确认"""
    sigs = []
    amt = rows[i].get('amount')
    if amt is None:
        return sigs, state
    box = _prev_vals(rows, i, 'amount', TH['step_box_days'])
    ma5_prev = _prev_vals(rows, i, 'amount', 5)
    if len(box) < 12 or len(ma5_prev) < 3:   # 数据不足
        return sigs, state
    lo, hi = min(box), max(box)
    ma5 = sum(ma5_prev) / len(ma5_prev)
    date = rows[i]['date']
    pending = state.get('vol_step_pending')

    if amt > hi and amt >= TH['step_ratio_5d'] * ma5:
        if pending and pending.get('dir') == 'up':
            n = date_diff_days(pending['first_date'], date)
            if n >= 1:
                sigs.append(_sig('volume', '量能上台阶·确认', 'alert',
                                 f'成交额{amt:.0f}亿连续{n + 1}日站稳20日箱体({lo:.0f}~{hi:.0f}亿)上方, '
                                 f'=前5日均量×{amt / ma5:.2f}——增量资金入场确认',
                                 {'amount': amt, 'box': [lo, hi], 'days': n + 1}))
                state['vol_step_pending'] = None
                return sigs, state
        state['vol_step_pending'] = {'dir': 'up', 'first_date': date}
        sigs.append(_sig('volume', '量能上台阶·待确认', 'warn',
                         f'成交额{amt:.0f}亿突破近{len(box)}日箱体上沿{hi:.0f}亿, '
                         f'=前5日均量({ma5:.0f}亿)×{amt / ma5:.2f}, 明日站稳则确认',
                         {'amount': amt, 'box': [lo, hi]}))
    elif amt < lo:
        sigs.append(_sig('volume', '量能下台阶', 'warn',
                         f'成交额{amt:.0f}亿跌破近{len(box)}日箱体下沿{lo:.0f}亿——量能萎缩',
                         {'amount': amt, 'box': [lo, hi]}))
        if pending and pending.get('dir') == 'up':
            sigs.append(_sig('volume', '量能上台阶·一日游', 'info',
                             f'{pending["first_date"]}的放量未能持续, 今日缩回箱体内', None))
            state['vol_step_pending'] = None
    else:
        # 箱体内: 昨日pending若隔>1日未确认视为一日游(下个交易日处理)
        if pending and pending.get('dir') == 'up' and pending['first_date'] != _last_trading_date(rows, i):
            state['vol_step_pending'] = None
    return sigs, state


def date_diff_days(d1, d2):
    """两日期间隔的序列行数近似(用自然日差, 确认逻辑够用)"""
    a = datetime.strptime(d1, '%Y-%m-%d')
    b = datetime.strptime(d2, '%Y-%m-%d')
    return (b - a).days


def _last_trading_date(rows, i):
    j = i - 1
    while j >= 0:
        if rows[j].get('amount') is not None:
            return rows[j]['date']
        j -= 1
    return None


def detect_vp_flip(rows, i):
    """2. 量价形态翻转: 近3日主导象限被反向象限取代"""
    sigs = []

    def quadrant(j):
        amt = rows[j].get('amount')
        pct = rows[j].get('sh_pct')
        ma5 = None
        prev = _prev_vals(rows, j, 'amount', 5)
        if prev:
            ma5 = sum(prev) / len(prev)
        if amt is None or pct is None or ma5 is None:
            return None
        vol_up = amt >= TH['vol_active_ratio'] * ma5
        vol_dn = amt < TH['vol_shrink_ratio'] * ma5
        px_up = pct > 0
        if px_up and vol_up:
            return '放量涨'
        if px_up and vol_dn:
            return '缩量涨'
        if not px_up and vol_up:
            return '放量跌'
        if not px_up and vol_dn:
            return '缩量跌'
        return '放量涨' if px_up else '放量跌'   # 中性量随价格方向

    q_today = quadrant(i)
    prev_qs = [quadrant(j) for j in range(max(0, i - 3), i)]
    prev_qs = [q for q in prev_qs if q]
    if not q_today or len(prev_qs) < 2:
        return sigs
    from collections import Counter
    dominant, cnt = Counter(prev_qs).most_common(1)[0]
    flip_map = {'放量涨': '放量跌', '缩量涨': '放量跌',
                '放量跌': '放量涨', '缩量跌': '放量涨'}
    if cnt >= 2 and q_today == flip_map.get(dominant) and q_today.startswith('放量'):
        bad = dominant in ('缩量涨', '放量涨') and q_today == '放量跌'
        sigs.append(_sig('vp', '量价形态翻转', 'alert' if bad else 'warn',
                         f'近3日主导形态「{dominant}」→今日「{q_today}」'
                         + ('——健康形态转恶化' if bad else '——弱势转强'),
                         {'from': dominant, 'to': q_today}))
    return sigs


def detect_breadth(rows, i):
    """3. 宽度翻转/连续恶化"""
    sigs = []
    up = rows[i].get('up')
    down = rows[i].get('down')
    prev_up = _prev_vals(rows, i, 'up', 1)
    if up is not None and prev_up:
        swing = up - prev_up[0]
        if abs(swing) >= TH['breadth_flip']:
            direction = '修复/亢奋' if swing > 0 else '崩塌'
            sigs.append(_sig('breadth', f'宽度单日翻转({direction})', 'alert',
                             f'上涨家数 {prev_up[0]}→{up} (摆动{swing:+d}), 情绪单日切换',
                             {'swing': swing}))
    if up is not None and up < TH['panic_up_count']:
        sigs.append(_sig('breadth', '极端恐慌宽度', 'alert',
                         f'上涨家数仅{up}(<{TH["panic_up_count"]}), 普跌恐慌',
                         {'up': up}))
    if up is not None and up > TH['euphoria_up_count']:
        sigs.append(_sig('breadth', '宽度亢奋', 'warn',
                         f'上涨家数{up}(>{TH["euphoria_up_count"]}), 普涨亢奋区',
                         {'up': up}))
    # 失血型阴跌: 连续N日下跌家数>阈值
    if down is not None:
        streak = 0
        j = i
        while j >= 0 and rows[j].get('down') is not None and rows[j]['down'] > TH['bleed_down_count']:
            streak += 1
            j -= 1
        if streak >= TH['bleed_down_days']:
            sigs.append(_sig('breadth', '失血型阴跌', 'alert',
                             f'下跌家数连续{streak}日>{TH["bleed_down_count"]}(今日{down})——无人接盘的失血下跌, '
                             f'非恐慌宣泄, 勿抄底',
                             {'streak': streak}))
    return sigs


def detect_limit_eco(rows, i):
    """4. 涨跌停生态斜率"""
    sigs = []
    ld = rows[i].get('limit_down')
    lu = rows[i].get('limit_up')
    lb = rows[i].get('lianban')
    prev_ld = _prev_vals(rows, i, 'limit_down', 1)
    prev_lb = _prev_vals(rows, i, 'lianban', 1)
    if ld is not None and prev_ld:
        p = prev_ld[0]
        for (lo_t, hi_t) in [TH['limit_down_acc_l1'], TH['limit_down_acc_l2']]:
            if p < lo_t and ld > hi_t:
                sigs.append(_sig('limit', '跌停潮加速', 'alert',
                                 f'跌停家数 {p}→{ld}, 恐慌蔓延(流动性踩踏风险)',
                                 {'limit_down': ld}))
                break
    if lu is not None and lu > TH['limit_up_euphoria']:
        sigs.append(_sig('limit', '涨停亢奋扩散', 'warn',
                         f'涨停{lu}家(>{TH["limit_up_euphoria"]}), 赚钱效应全面扩散——高位警惕',
                         {'limit_up': lu}))
    if lb is not None and prev_lb and prev_lb[0] is not None:
        drop = prev_lb[0] - lb
        if drop >= TH['lianban_drop']:
            sigs.append(_sig('limit', '连板高度塌陷', 'warn',
                             f'最高连板 {prev_lb[0]}→{lb} (掉{drop}级), 情绪退潮领先信号',
                             {'lianban': lb}))
    return sigs


def detect_iv(rows, i):
    """5. IV变化: 跳升/高位回落/分位/期限倒挂
    ⚠换月伪影防护: 对比前一日时若ATM到期月不同, 改用iv_months里同到期月的IV"""
    sigs = []
    iv = rows[i].get('iv')
    if iv is None:
        return sigs
    # 同到期月的前一日IV
    prev_iv = None
    j = i - 1
    while j >= 0:
        pr = rows[j]
        if pr.get('iv') is not None:
            if pr.get('iv_exp') == rows[i].get('iv_exp'):
                prev_iv = pr['iv']
            else:
                # 换月: 用前一日iv_months中今日ATM月的IV
                pm = pr.get('iv_months') or {}
                prev_iv = pm.get(rows[i].get('iv_exp'))
            break
        j -= 1
    hist = _prev_vals(rows, i, 'iv', TH['iv_pct_window'])
    if prev_iv is not None:
        delta = iv - prev_iv
        if delta >= TH['iv_jump']:
            px = rows[i].get('sh_pct')
            if px is not None and px > 1:
                tail = '大涨日IV急升=追涨情绪/买方拥挤——警惕买权博反弹被降波双杀'
            else:
                tail = '事件性恐慌——期权买方吃亏, 卖方收租窗口'
            sigs.append(_sig('iv', 'IV单日跳升', 'alert',
                             f'ATM IV {prev_iv:.1f}→{iv:.1f} (+{delta:.1f}点, 同月对比), {tail}',
                             {'iv': iv, 'delta': delta}))
        else:
            p_prev = _pctile(hist, prev_iv) if hist else None
            if delta <= TH['iv_drop_fast'] and p_prev is not None and p_prev >= 75:
                sigs.append(_sig('iv', 'IV高位快速回落', 'warn',
                                 f'ATM IV {prev_iv:.1f}→{iv:.1f} ({delta:.1f}点, 同月对比), 前值处近期高位——降波窗口, '
                                 f'卖方落袋/勿新开买方',
                                 {'iv': iv, 'delta': delta}))
    if hist and len(hist) >= 15:
        p = _pctile(hist, iv)
        if p is not None and p >= TH['iv_pct_high']:
            sigs.append(_sig('iv', 'IV极高分位', 'info',
                             f'ATM IV {iv:.1f} 处近{len(hist)}日{p:.0f}分位——权利金贵, 卖方策略占优',
                             {'iv': iv, 'pctile': p}))
    slope = rows[i].get('iv_term_slope')
    prev_slopes = _prev_vals(rows, i, 'iv_term_slope', TH['term_z_window'])
    if slope is not None and len(prev_slopes) >= 8:
        mean = sum(prev_slopes) / len(prev_slopes)
        var = sum((x - mean) ** 2 for x in prev_slopes) / len(prev_slopes)
        std = var ** 0.5
        # 倒挂异常 = 斜率显著高于自身基线(近月相对飙升=短期事件定价)
        if std > 0.5 and slope > TH['term_inversion'] and (slope - mean) > TH['term_z_alert'] * std:
            sigs.append(_sig('iv', 'IV期限结构陡峭化', 'warn',
                             f'近月−远月IV斜率 {slope:+.1f} (自身{len(prev_slopes)}日基线{mean:+.1f}, 偏离{(slope - mean) / std:.1f}σ), '
                             f'市场在为短期事件定价——恐慌偏脉冲式',
                             {'term_slope': slope, 'baseline': round(mean, 2)}))
    return sigs


def detect_margin(rows, i):
    """6. 两融拐点 (T+1滞后, 文案注明)"""
    sigs = []
    m = rows[i].get('margin')
    if m is None:
        return sigs
    prev = _prev_vals(rows, i, 'margin', TH['margin_flip_days'] + 2)
    if len(prev) < TH['margin_flip_days'] + 1:
        return sigs
    diffs = [prev[k + 1] - prev[k] for k in range(len(prev) - 1)]
    cur_diff = m - prev[-1]
    recent = diffs[-(TH['margin_flip_days'] - 1):]
    if all(d > 0 for d in recent) and cur_diff < -abs(sum(recent)) * 0.5:
        sigs.append(_sig('margin', '两融流入拐点向下', 'warn',
                         f'融资余额连续{len(recent)}日流入后转流出(今日{cur_diff:+.0f}亿, T+1口径)——杠杆资金撤退',
                         {'margin': m, 'delta': cur_diff}))
    elif all(d < 0 for d in recent) and cur_diff > abs(sum(recent)) * 0.5:
        sigs.append(_sig('margin', '两融流出拐点向上', 'info',
                         f'融资余额连续{len(recent)}日流出后转流入(今日{cur_diff:+.0f}亿, T+1口径)',
                         {'margin': m, 'delta': cur_diff}))
    if cur_diff <= TH['margin_crash']:
        sigs.append(_sig('margin', '两融单日去杠杆', 'alert',
                         f'融资余额单日{cur_diff:+.0f}亿(≤{TH["margin_crash"]}亿)——去杠杆加速',
                         {'delta': cur_diff}))
    return sigs


def detect_basis(rows, i):
    """7. 基差变化速度"""
    sigs = []
    bp = rows[i].get('basis_pct')
    if bp is None:
        return sigs
    prev = _prev_vals(rows, i, 'basis_pct', 1)
    if not prev:
        return sigs
    delta = bp - prev[0]
    if delta <= TH['basis_deepen']:
        sigs.append(_sig('basis', '贴水急速加深', 'warn',
                         f'IF基差 {prev[0]:+.2f}%→{bp:+.2f}% (单日{delta:+.2f}pct), 对冲盘挤兑',
                         {'basis_pct': bp}))
    elif prev[0] < -0.2 and bp > prev[0] and (bp >= 0 or (bp - prev[0]) >= abs(prev[0]) * TH['basis_converge_ratio']):
        sigs.append(_sig('basis', '贴水快速收敛', 'info',
                         f'IF基差 {prev[0]:+.2f}%→{bp:+.2f}%, 空头平仓/反弹动能',
                         {'basis_pct': bp}))
    return sigs


def detect_etf_flow(rows, i):
    """8. ETF份额异动 (沪市四大宽基合计)"""
    sigs = []
    sh = rows[i].get('etf_shares')
    prev = _prev_vals(rows, i, 'etf_shares', 1)
    if sh is None or not prev:
        return sigs
    p = prev[0]
    if p <= 0:
        return sigs
    chg = (sh - p) / p * 100
    abs_chg = sh - p
    if chg >= TH['etf_inflow_pct'] and abs_chg >= TH['etf_inflow_abs']:
        sigs.append(_sig('etf', '宽基ETF份额异动申购', 'info',
                         f'四大宽基ETF份额 {p:.0f}→{sh:.0f}亿份 (+{chg:.1f}%, +{abs_chg:.0f}亿份), 疑似国家队/机构托底',
                         {'shares': sh, 'chg_pct': chg}))
    elif chg <= -TH['etf_inflow_pct'] and abs_chg <= -TH['etf_inflow_abs']:
        sigs.append(_sig('etf', '宽基ETF份额异动赎回', 'info',
                         f'四大宽基ETF份额 {p:.0f}→{sh:.0f}亿份 ({chg:.1f}%), 机构兑现/撤离',
                         {'shares': sh, 'chg_pct': chg}))
    return sigs


# ================= 共振剧本 =================

def judge_resonance(sigs, rows, i):
    """根据信号组合输出剧本; 返回(playbook_key, playbook_text)或(None, None)"""
    fams = {s['family'] for s in sigs if s['level'] in ('warn', 'alert')}
    names = {s['name'] for s in sigs}
    alerts = {s['name'] for s in sigs if s['level'] == 'alert'}
    amt = rows[i].get('amount')
    up = rows[i].get('up')
    lu = rows[i].get('limit_up')
    iv = rows[i].get('iv')

    step_up = any(n.startswith('量能上台阶') for n in names)
    step_down = '量能下台阶' in names
    panic_breadth = ('极端恐慌宽度' in names or '跌停潮加速' in alerts or
                     (up is not None and up < TH['panic_up_count']))
    iv_jump = 'IV单日跳升' in names
    iv_fall = 'IV高位快速回落' in names
    basis_conv = '贴水快速收敛' in names
    euphoria_breadth = up is not None and up > TH['euphoria_up_count']
    euphoria_limit = lu is not None and lu > TH['limit_up_euphoria']
    bleed = '失血型阴跌' in names
    margin_out = any(n.startswith('两融') and '向下' in n or n == '两融单日去杠杆' for n in names)

    # 恐慌宣泄: 极端宽度 + (IV跳升/放量/跌停潮/去杠杆/贴水加深 任一确认)
    panic_confirm = (iv_jump or '跌停潮加速' in alerts or '两融单日去杠杆' in names
                     or '贴水急速加深' in names or 'volume' in fams)
    if panic_breadth and panic_confirm:
        return ('panic', '恐慌宣泄：不割肉(除非个股逻辑破坏)；IV高位可卖虚值Put收租；'
                         '等次日缩量确认出清, 勿当日抄底')
    # 底部点火
    if step_up and sum([euphoria_breadth, iv_fall, basis_conv, euphoria_limit]) >= 2:
        return ('ignition', '底部点火/增量入场：机动仓位分批启用；卖方策略占优(高IV卖Put)；'
                            '禁忌=追高买期权博反弹')
    # 顶部亢奋
    if euphoria_limit and step_up and euphoria_breadth:
        return ('euphoria', '顶部亢奋：持仓卖Covered Call锁利；触发减仓纪律；这是止盈点不是追高点')
    # 阴跌失血
    if bleed and (step_down or margin_out or 'iv' in fams):
        return ('bleed', '阴跌失血：不动作, 勿抄底；低IV时可便宜买长期限Put做保护；'
                         '等待恐慌宣泄(放量+极端宽度)出现再评估')
    if len(fams) >= TH['resonance_min_families']:
        return ('multi', f'多信号切换：{len(fams)}族信号同日触发({"/".join(sorted(fams))}), 无单一剧本, 逐条核对上方明细')
    return (None, None)


# ================= 当日实际数值快照 =================

def build_values(rows, i):
    """当日8信号族底层指标实际数值(附对比基准), 静默日也输出。
    单位: amount/margin=亿, etf=亿份, iv/basis=百分点。"""
    r = rows[i]
    vals = {'date': r['date']}
    amt = r.get('amount')
    if amt is not None:
        ma5 = _ma(rows, i, 'amount', 5)
        box = [rows[j].get('amount') for j in range(max(0, i - TH['step_box_days']), i)]
        box = [b for b in box if b is not None]
        vals['amount'] = {'v': round(amt),
                          'ma5': round(ma5) if ma5 else None,
                          'box_min': round(min(box)) if box else None,
                          'box_max': round(max(box)) if box else None}
    if r.get('up') is not None:
        vals['breadth'] = {'up': r.get('up'), 'down': r.get('down'),
                           'limit_up': r.get('limit_up'), 'limit_down': r.get('limit_down'),
                           'lianban': r.get('lianban')}
    if r.get('iv') is not None:
        ivs = [rows[j].get('iv') for j in range(max(0, i - TH['iv_pct_window']), i)
               if rows[j].get('iv') is not None]
        vals['iv'] = {'v': round(r['iv'], 1), 'pctile': _pctile(ivs, r['iv']),
                      'term_slope': (round(r['iv_term_slope'], 1)
                                     if r.get('iv_term_slope') is not None else None)}
    if r.get('margin') is not None:
        prev = _prev_vals(rows, i, 'margin', 1)
        vals['margin'] = {'v': round(r['margin']),
                          'delta': round(r['margin'] - prev[0]) if prev else None}
    else:
        # 两融T+1: 当日报告时当天数据未公布, 回退最近可得值并标注其日期
        for j in range(i - 1, -1, -1):
            if rows[j].get('margin') is not None:
                pv = _prev_vals(rows, j, 'margin', 1)
                vals['margin'] = {'v': round(rows[j]['margin']), 'asof': rows[j]['date'],
                                  'delta': round(rows[j]['margin'] - pv[0]) if pv else None}
                break
    if r.get('basis_pct') is not None:
        prev = _prev_vals(rows, i, 'basis_pct', 1)
        vals['basis'] = {'v': round(r['basis_pct'], 2),
                         'delta': round(r['basis_pct'] - prev[0], 2) if prev else None}
    if r.get('etf_shares') is not None:
        prev = _prev_vals(rows, i, 'etf_shares', 1)
        vals['etf'] = {'v': round(r['etf_shares'], 1),
                       'delta': round(r['etf_shares'] - prev[0], 1) if prev else None}
    else:
        # ETF份额T+1(上交所当日清算后才出): 回退最近可得值并标注其日期
        for j in range(i - 1, -1, -1):
            if rows[j].get('etf_shares') is not None:
                pv = _prev_vals(rows, j, 'etf_shares', 1)
                vals['etf'] = {'v': round(rows[j]['etf_shares'], 1), 'asof': rows[j]['date'],
                               'delta': round(rows[j]['etf_shares'] - pv[0], 1) if pv else None}
                break
    return vals


# ================= 主入口 =================

def detect_day(rows, i, state=None):
    """检测第i日; 返回(result, new_state)"""
    state = dict(state or {})
    sigs = []
    vs, state = detect_volume_step(rows, i, state)
    sigs += vs
    sigs += detect_vp_flip(rows, i)
    sigs += detect_breadth(rows, i)
    sigs += detect_limit_eco(rows, i)
    sigs += detect_iv(rows, i)
    sigs += detect_margin(rows, i)
    sigs += detect_basis(rows, i)
    sigs += detect_etf_flow(rows, i)

    level_rank = {'alert': 0, 'warn': 1, 'info': 2}
    sigs.sort(key=lambda s: level_rank.get(s['level'], 9))
    playbook, playbook_text = judge_resonance(sigs, rows, i)
    result = {
        'date': rows[i]['date'],
        'signals': sigs,
        'quiet': not sigs,
        'playbook': playbook,
        'playbook_text': playbook_text,
        'n_families': len({s['family'] for s in sigs}),
        'state_snapshot': state.get('vol_step_pending'),
        'values': build_values(rows, i),
    }
    if playbook:
        state['recent_playbook'] = {'date': rows[i]['date'], 'playbook': playbook}
    return result, state


def attach_regime(result, verbose=False):
    """daily_report.run() 7g步挂载: 增量采集+全序列回放检测+挂载 result['market_regime']。

    - 仅当报告日期==今天时才跑 market_extras.fetch_today() (盘前/补跑历史日期会把
      过期数据写进今日文件, 此时只用已落盘history)。
    - iv_series.rebuild() 幂等, 从option-tracker当日快照续算。
    - detect_day需要跨天state(量能台阶待确认), 因此每次从头回放整个序列(纯规则, 66日毫秒级)。
    - 任何失败只标degraded, 不抛异常。
    """
    from datetime import date as _date
    iso = ''
    try:
        rep_date = str(result.get('date') or '')
        if len(rep_date) == 8 and rep_date.isdigit():
            iso = f'{rep_date[:4]}-{rep_date[4:6]}-{rep_date[6:8]}'
        else:
            iso = rep_date
        today = _date.today().isoformat()
        if iso == today:
            try:
                from collectors.market_extras import fetch_today
                fetch_today(verbose=False)
            except Exception as e:
                if verbose:
                    print(f'  [regime] market_extras增量采集失败(用已有history): {e}', file=sys.stderr)
        try:
            from analysis.iv_series import rebuild
            rebuild(verbose=False)
        except Exception as e:
            if verbose:
                print(f'  [regime] IV序列重建失败(用已有iv_history): {e}', file=sys.stderr)

        rows = build_series(verbose=False)
        idx = next((i for i, r in enumerate(rows) if r['date'] == iso), None)
        if idx is None:
            result['market_regime'] = {
                'date': iso, 'quiet': True, 'degraded': f'序列中无{iso}(数据未落盘或非交易日)',
                'playbook': None, 'playbook_text': '', 'signals': [], 'n_families': 0}
            return
        state = {}
        res = None
        for i in range(idx + 1):
            res, state = detect_day(rows, i, state)
        result['market_regime'] = {
            'date': res['date'], 'quiet': res['quiet'],
            'playbook': res['playbook'], 'playbook_text': res['playbook_text'],
            'n_families': res['n_families'],
            'signals': [{'family': s['family'], 'name': s['name'],
                         'level': s['level'], 'detail': s['detail']} for s in res['signals']],
            'state_snapshot': res.get('state_snapshot'),
            'values': (res or {}).get('values'),
        }
        if verbose:
            if res['quiet']:
                print('🌡 市场温度计: 无状态切换信号', file=sys.stderr)
            elif res['playbook']:
                print(f'🌡 市场温度计: 剧本【{res["playbook"]}】({len(res["signals"])}条信号)', file=sys.stderr)
            else:
                print(f'🌡 市场温度计: {res["n_families"]}族{len(res["signals"])}条信号触发', file=sys.stderr)
    except Exception as e:
        result['market_regime'] = {
            'date': iso, 'quiet': True, 'degraded': str(e),
            'playbook': None, 'playbook_text': '', 'signals': [], 'n_families': 0}
        if verbose:
            print(f'  ⚠️ 市场温度计检测失败(不影响报告): {e}', file=sys.stderr)


def format_text(result, rows=None, i=None):
    """样板文本输出"""
    lines = [f"🌡 市场温度计 {result['date']}"]
    if result['quiet']:
        lines.append('  无状态切换信号')
        return '\n'.join(lines)
    if result['playbook']:
        lines.append(f"  ⚡ 剧本【{result['playbook']}】: {result['playbook_text']}")
    icon = {'alert': '🔴', 'warn': '🟡', 'info': '🔵'}
    for s in result['signals']:
        lines.append(f"  {icon.get(s['level'], '·')} [{s['family']}] {s['name']}: {s['detail']}")
    return '\n'.join(lines)


if __name__ == '__main__':
    rows = build_series(verbose=True)
    state = {}
    for i in range(len(rows)):
        res, state = detect_day(rows, i, state)
        if not res['quiet']:
            print()
            print(format_text(res))
