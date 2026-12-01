#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""概念板块资金意图矩阵（正式版, 2026-09-24转正接入run_all.py）
p0「资金全景图」: 四象限计数大卡片 + 资金面研判
p1「失血强度榜」: 抽血率TOP5 (避坑)
p2「对倒嫌疑榜」: 巨量不留钱TOP5 (避坑)
p3「主攻方向榜」: 三共振TOP5 (寻宝)
p4「潜伏吸筹榜」: 钱进价未动TOP5 (寻宝)
指标: 留存率=净额/总成交(决心), 能量=总成交/公司家数(活跃度,亿/只)
空区诚实显示, 不放宽门槛凑数
数据源: 净额/留存率=同花顺主力资金流(超大单+大单, 与APP同口径, collectors/ths_mainforce);
        总额/能量/涨跌幅=akshare同花顺全量概念资金流(全口径);
        主动净额=全口径净额(主动买-主动卖), 与主力背离时标注派发/吸筹嫌疑
"""
import os, sys, json
for k in ['HTTPS_PROXY','https_proxy','HTTP_PROXY','http_proxy']: os.environ.pop(k, None)
sys.path.insert(0, os.path.expanduser('~/stock-analysis-pro'))
sys.path.insert(0, os.path.expanduser('~/stock-analysis-pro/scripts/daily_content'))
import requests
import akshare as ak
import pandas as pd
from datetime import datetime, timedelta

from generate_concept_html import is_bucket_concept
from collectors.ths_mainforce import fetch_concept_main_force
from collectors.ths_board_hist import load_board_volume_ratio, ensure_history_fresh

OUT_DIR = os.path.expanduser('~/stock-analysis-pro/output/daily_content')
CACHE_DIR = os.path.expanduser('~/stock-analysis-pro/cache/daily_content')

MIN_AMOUNT = 50     # 失血榜总成交门槛(亿)
MIN_NET = 3         # |净额|门槛(亿)
MIN_AMOUNT_LURK = 30    # 潜伏榜总成交门槛(亿, 防小板块单笔大单假信号)
VR_FIRM = 1.2           # 主攻榜板块量比下限(温和放量以上)
VR_LURK_LO = 1.1        # 潜伏榜板块量比区间下限(开始有资金注意)
VR_LURK_HI = 3.0        # 潜伏榜板块量比区间上限(爆量滞涨=对倒嫌疑, 不是吸筹)
N_PER_ZONE = 5      # 每区显示条数
N_CACHE = 10        # 每区缓存条数(>10取top10, 不足全缓存)
ZONE_NAMES = ['bleed', 'fake', 'firm', 'lurk']


def trading_date():
    now = datetime.now()
    d = now if (now.hour, now.minute) >= (15, 30) else now - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime('%Y年%m月%d日'), d.strftime('%Y%m%d')


def _fetch_ths_concept_fund_flow():
    """Custom fetcher for THS concept fund flow (bypasses akshare column mismatch bug 2026-11-30)
    THS now returns 11 columns including 当前价(元); akshare expects 11 but with different names.
    Returns DataFrame with columns matching generate_matrix.py expectations."""
    import io
    from bs4 import BeautifulSoup
    import py_mini_racer
    from akshare.stock_feature.stock_fund_flow import _get_file_content_ths
    
    js_code = py_mini_racer.MiniRacer()
    js_content = _get_file_content_ths('ths.js')
    js_code.eval(js_content)
    v_code = js_code.call('v')
    headers = {
        'Accept': 'text/html, */*; q=0.01',
        'hexin-v': v_code,
        'Host': 'data.10jqka.com.cn',
        'Referer': 'http://data.10jqka.com.cn/funds/gnzjl/',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'X-Requested-With': 'XMLHttpRequest',
    }
    # Get page count
    url = 'http://data.10jqka.com.cn/funds/gnzjl/field/tradezdf/order/desc/ajax/1/free/1/'
    r = requests.get(url, headers=headers)
    soup = BeautifulSoup(r.text, features='lxml')
    raw_page = soup.find(name='span', attrs={'class': 'page_info'}).text
    page_num = int(raw_page.split('/')[1])
    
    # Fetch all pages
    big_df = pd.DataFrame()
    for page in range(1, page_num + 1):
        js_code = py_mini_racer.MiniRacer()
        js_content = _get_file_content_ths('ths.js')
        js_code.eval(js_content)
        v_code = js_code.call('v')
        headers['hexin-v'] = v_code
        url_p = f'http://data.10jqka.com.cn/funds/gnzjl/field/tradezdf/order/desc/page/{page}/ajax/1/free/1/'
        r = requests.get(url_p, headers=headers)
        dfs = pd.read_html(io.StringIO(r.text))
        if dfs:
            big_df = pd.concat([big_df, dfs[0]], ignore_index=True)
    
    # Rename columns to match generate_matrix.py expectations
    col_map = {
        '涨跌幅': '行业-涨跌幅',
        '涨跌幅.1': '领涨股-涨跌幅',
        '流入资金(亿)': '流入资金',
        '流出资金(亿)': '流出资金',
        '净额(亿)': '净额',
    }
    big_df = big_df.rename(columns=col_map)
    # 涨跌幅列带%号字符串(如'8.37%'), akshare原生会清洗, 自定义抓取必须自己去掉,
    # 否则下游 to_numeric 全变NaN → 四象限全0 (2026-11-30实际发生的bug)
    for c in ['行业-涨跌幅', '领涨股-涨跌幅']:
        if c in big_df.columns:
            big_df[c] = big_df[c].astype(str).str.rstrip('%').str.replace('--', '', regex=False)
    return big_df


def fetch_data():
    """全量概念: 主力四单资金(同花顺官方口径) + 全口径总额/主动净额(akshare gnzjl)
    净额/留存率 = 主力口径(超大单+大单); 总额/能量 = 全口径(活跃度基准);
    主动净额 = 全口径净额(主动买-主动卖), 用于背离信号"""
    df = _fetch_ths_concept_fund_flow()
    for c in ['流入资金','流出资金','净额','行业-涨跌幅','公司家数','领涨股-涨跌幅']:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    df = df[~df['行业'].apply(is_bucket_concept)].copy()
    df['总额'] = df['流入资金'] + df['流出资金']
    df['能量'] = df['总额'] / df['公司家数']
    df['主动净额'] = df['净额']          # 全口径=主动买-主动卖(与主力口径正交, 不可相加)

    mf = fetch_concept_main_force()
    n_miss = 0
    mf_rows = []
    for name in df['行业']:
        m = mf.get(name)
        if m:
            mf_rows.append(m)
        else:
            n_miss += 1
            mf_rows.append({k: None for k in ['super_net','big_net','medium_net','small_net','main_net','main_in','main_out']})
    mfdf = pd.DataFrame(mf_rows, index=df.index)
    df['净额'] = mfdf['main_net']                 # 主力净额(亿) = 超大单+大单
    df['超大单'] = mfdf['super_net']
    df['大单'] = mfdf['big_net']
    df['中单'] = mfdf['medium_net']
    df['小单'] = mfdf['small_net']
    df['主力总额'] = mfdf['main_in'] + mfdf['main_out']
    df['留存率'] = df['净额'] / df['主力总额'] * 100   # 主力决心: 主力净额/主力总成交
    # 无主力数据的概念(映射缺失/接口失败)剔除, 避免NaN参与排序
    df = df[df['净额'].notna()].copy()
    print(f'✓ 主力口径合并: {len(df)}概念 (缺失剔除{n_miss})')
    return df


CSS_BASE = '''
* { margin:0; padding:0; box-sizing:border-box; }
body { width:1080px; height:1920px; overflow:hidden;
  background:linear-gradient(160deg,#faf9f6 0%,#f5f3ee 55%,#f0ece2 100%);
  font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif; position:relative; }
.header { padding:62px 46px 0; }
.kicker { display:inline-block; font-size:28px; font-weight:800; letter-spacing:3px; color:#b8860b;
  border:2px solid #d4af37; border-radius:10px; padding:6px 16px; background:rgba(212,175,55,0.08); }
.title { font-size:86px; font-weight:900; color:#1a1a1a; margin-top:20px; letter-spacing:2px; }
.title .gold { color:#b8860b; } .title .red { color:#c0141c; } .title .green { color:#1d7a2f; }
.sub { font-size:32px; color:#888; margin-top:12px; font-weight:600; }
.verdict { margin:30px 46px 0; background:#fff; border:2px solid #d4af37; border-left:12px solid #b8860b;
  border-radius:16px; padding:24px 30px; font-size:38px; font-weight:800; color:#1a1a1a;
  line-height:1.5; box-shadow:0 4px 14px rgba(184,134,11,0.10); word-break:keep-all; }
.verdict .red { color:#dc143c; } .verdict .green { color:#228b22; }
.vsub { display:block; font-size:28px; font-weight:700; color:#888; margin-top:8px; }
.section { margin:28px 46px 0; background:#fff; border:2px solid #d4af37; border-radius:22px;
  padding:30px 28px 22px; box-shadow:0 4px 18px rgba(212,175,55,0.12); }
.sec-title { font-size:48px; font-weight:900; color:#1a1a1a; margin-bottom:6px; letter-spacing:1px; }
.sec-title .tag { font-size:27px; font-weight:700; color:#fff; border-radius:8px; padding:5px 14px;
  margin-left:12px; vertical-align:middle; letter-spacing:2px; }
.tag.warn { background:linear-gradient(90deg,#c0392b,#922b21); }
.tag.gold { background:linear-gradient(90deg,#d4af37,#b8860b); }
.tag.green { background:linear-gradient(90deg,#27ae60,#1d7a2f); }
.sec-note { font-size:28px; color:#999; margin-bottom:18px; font-weight:600; line-height:1.4; }
.footer { position:absolute; bottom:34px; left:0; right:0; text-align:center;
  font-size:26px; color:#999; font-weight:600; letter-spacing:1px; }
.footer .brand { color:#b8860b; font-weight:800; }
.lempty { font-size:34px; color:#aaa; padding:40px 4px; font-weight:600; text-align:center; }
.erow { display:flex; align-items:center; padding:28px 6px 24px; border-bottom:1px solid #f0ead9; }
.erow:last-child { border-bottom:none; }
.erank { width:64px; font-size:52px; font-weight:900; color:#d4af37; text-align:center; }
.emain { flex:1; min-width:0; padding-right:14px; }
.eline { display:flex; align-items:baseline; gap:14px; }
.ename { font-size:44px; font-weight:800; color:#1a1a1a; }
.ebadge { font-size:24px; font-weight:800; border-radius:6px; padding:3px 11px; white-space:nowrap; }
.badge-fire { color:#fff; background:linear-gradient(90deg,#e67e22,#c0392b); }
.badge-calm { color:#7a5c00; background:#f4e9c8; border:1px solid #e0cd90; }
.badge-dv { color:#fff; background:#c0392b; }
.badge-absorb { color:#fff; background:linear-gradient(90deg,#27ae60,#1d7a2f); }
.badge-new { color:#fff; background:linear-gradient(90deg,#d4af37,#b8860b); }
.echg { font-size:34px; font-weight:700; margin-left:auto; white-space:nowrap; }
.etrack { height:16px; background:#f4efe2; border-radius:8px; margin:14px 0 11px; overflow:hidden; }
.ebar { height:100%; border-radius:7px; }
.emeta { font-size:22px; color:#999; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.eval { width:210px; text-align:right; font-size:60px; font-weight:900; letter-spacing:-1px; }
.eval .unit { font-size:30px; font-weight:700; margin-left:2px; }
.quad { margin:24px 46px 0; display:flex; gap:14px; }
.qbox { flex:1; background:#fff; border:2px solid #e0d9c8; border-radius:16px; padding:16px 8px; text-align:center; }
.qbox .qn { font-size:54px; font-weight:900; }
.qbox .ql { font-size:25px; color:#666; font-weight:700; margin-top:4px; }
.qbox.h .qn { color:#dc143c; } .qbox.w .qn { color:#b8860b; }
.qbox.l .qn { color:#228b22; } .qbox.b .qn { color:#666; }
'''


def energy_badge(e, med):
    if e >= med * 1.6:
        return f'<span class="ebadge badge-fire">🔥能量{e:.1f}亿</span>'
    return f'<span class="ebadge badge-calm">能量{e:.1f}亿</span>'


def vr_badge(vr):
    """板块量比徽章: 今日总额/自身近20日均额 (时序自比, 免疫成分股数量/天生活跃度差异)"""
    if vr is None or pd.isna(vr):
        return ''
    if vr >= 2.0:
        return f'<span class="ebadge badge-fire">🔥板块量比{vr:.1f}</span>'
    if vr >= 1.2:
        return f'<span class="ebadge badge-absorb">量比{vr:.1f}</span>'
    return f'<span class="ebadge badge-calm">量比{vr:.1f}</span>'


def merge_volume_ratio(df):
    """合并板块量比(概念日K历史缓存, collectors/ths_board_hist)
    量比 = 今日额/自身20日均额, 分子分母同用 d.10jqka K线成交额, 内部自洽。
    实测(2026-10-12): gnzjl流入+流出 ≈ 0.65×真实成交额(非双侧记账翻倍),
    仅用于离群校验: K线今日额 < gnzjl总额×0.4 视为该板块K线数据异常 → 量比NaN降级。
    缓存缺失/新概念历史不足时 量比20=NaN, 筛选逻辑自动降级"""
    ratios = load_board_volume_ratio()
    if not ratios:
        print('⚠ 无板块历史缓存(先跑 collectors/ths_board_hist.py), 量比降级为空')
        df['量比20'] = float('nan')
        df['均额20'] = float('nan')
        return df, 0
    df['均额20'] = df['行业'].map(lambda n: ratios.get(n, {}).get('avg20'))
    df['量比20'] = df['行业'].map(lambda n: ratios.get(n, {}).get('ratio'))
    # 离群校验: K线今日额 vs gnzjl总额(≈0.65×真实额)
    k_today = df['行业'].map(lambda n: ratios.get(n, {}).get('today_amt'))
    bad = k_today < df['总额'] * 0.4
    n_bad = int(bad.sum())
    if n_bad:
        print(f'⚠ {n_bad}个概念K线今日额与gnzjl严重不符(数据异常), 量比降级: '
              f'{df.loc[bad, "行业"].head(5).tolist()}')
        df.loc[bad, '量比20'] = float('nan')
        df.loc[bad, '均额20'] = float('nan')
    n_hit = int(df['量比20'].notna().sum())
    print(f'✓ 板块量比合并: {n_hit}/{len(df)} 概念命中历史缓存')
    return df, n_hit


# ---------- 四区选择 + 缓存 ----------
def select_zones(active, med):
    """四区筛选, 每区按排序取前N_CACHE(10)条用于缓存, 显示时取前N_PER_ZONE(5)
    firm/lurk 用板块量比(时序自比)衡量资金活跃; 量比缺失(缓存冷启动/新概念)时降级:
      firm 退回旧口径 能量≥med, lurk 只用总额门槛"""
    zones = {}
    zones['bleed'] = active[(active['净额'] <= -MIN_NET) & (active['总额'] >= MIN_AMOUNT)] \
        .sort_values('留存率').head(N_CACHE)
    zones['fake'] = active[(active['行业-涨跌幅'] > 0.8) & (active['净额'] > 0) &
                           (active['留存率'] < 1.5) & (active['总额'] >= 100)] \
        .sort_values('总额', ascending=False).head(N_CACHE)
    has_vr = active['量比20'].notna()
    firm_energy_ok = (has_vr & (active['量比20'] >= VR_FIRM)) | (~has_vr & (active['能量'] >= med))
    zones['firm'] = active[(active['行业-涨跌幅'] >= 0.5) & (active['净额'] >= MIN_NET) &
                           (active['留存率'] >= 3) & firm_energy_ok] \
        .sort_values('留存率', ascending=False).head(N_CACHE)
    lurk_vr_ok = (has_vr & (active['量比20'] >= VR_LURK_LO) & (active['量比20'] <= VR_LURK_HI)) | ~has_vr
    zones['lurk'] = active[(active['行业-涨跌幅'] < 0.5) & (active['净额'] >= MIN_NET) &
                           (active['留存率'] >= 4) & (active['总额'] >= MIN_AMOUNT_LURK) & lurk_vr_ok] \
        .sort_values('留存率', ascending=False).head(N_CACHE)
    return zones


def save_zones_cache(zones, date_key):
    os.makedirs(CACHE_DIR, exist_ok=True)
    data = {}
    for zname, zdf in zones.items():
        data[zname] = [{'name': r['行业'], '留存率': round(float(r['留存率']), 2),
                        '净额': round(float(r['净额']), 2), '涨幅': round(float(r['行业-涨跌幅']), 2)}
                       for _, r in zdf.iterrows()]
    path = os.path.join(CACHE_DIR, f'matrix_zone_cache_{date_key}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f'✓ 四区缓存已保存: {path}')


def load_yesterday_zones(date_key):
    """往前找最近一个交易日的四区缓存, 返回 {zone: set(names)}; 找不到返回None"""
    d = datetime.strptime(date_key, '%Y%m%d')
    for back in range(1, 10):
        prev = (d - timedelta(days=back)).strftime('%Y%m%d')
        path = os.path.join(CACHE_DIR, f'matrix_zone_cache_{prev}.json')
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    cached = json.load(f)
                print(f'✓ 加载昨日四区缓存: {path}')
                return {z: set(item['name'] for item in cached.get(z, [])) for z in ZONE_NAMES}
            except Exception as e:
                print(f'⚠ 缓存加载失败: {e}')
                return None
    print('⚠ 无历史四区缓存, 本次全部标记NEW')
    return None


def divergence_badge(r):
    """主力口径(超大单+大单)与全口径主动净额(主动买-主动卖)背离信号
    主力流出≥0.5亿+主动流入≥2亿 => 派发嫌疑(散户抢筹主力出货); 反向 => 吸筹嫌疑"""
    mn, an = r.get('净额', 0), r.get('主动净额', 0)
    if pd.isna(mn) or pd.isna(an):
        return ''
    if mn <= -0.5 and an >= 2:
        return '<span class="ebadge badge-dv">⚠派发</span>'
    if mn >= 0.5 and an <= -2:
        return '<span class="ebadge badge-absorb">吸筹</span>'
    return ''


def active_meta(r):
    """主动净额小注: 全口径主动买卖方向"""
    an = r.get('主动净额', None)
    if an is None or pd.isna(an):
        return ''
    return f" · 主动{an:+.1f}亿"


def build_row(i, r, med, mode, is_new=False):
    """mode: bleed(失血,绿条) / fake(对倒,红条) / firm(主攻,金条) / lurk(潜伏,金条)
    净额=主力口径(超大单+大单); meta附主动净额(全口径)"""
    name = r['行业']
    chg = r['行业-涨跌幅']
    chg_color = '#dc143c' if chg > 0 else '#228b22'
    badge = energy_badge(r['能量'], med)
    if mode in ('firm', 'lurk'):
        badge = vr_badge(r.get('量比20')) or badge
    new_badge = '<span class="ebadge badge-new">NEW</span>' if is_new else ''
    dv_main = divergence_badge(r)

    if mode == 'bleed':
        dv = dv_main or ('<span class="ebadge badge-dv">⚠背离</span>' if chg > 0.3 else '')
        bar_pct = min(abs(r['留存率']) / 30 * 100, 100)
        bar = 'linear-gradient(90deg,#5cb87a,#1d7a2f)'
        val_color = '#1d7a2f'
        val = f"-{abs(r['留存率']):.1f}<span class='unit'>%</span>"
        meta = f"主力{r['净额']:+.1f}亿 · 成交{r['总额']:.0f}亿{active_meta(r)} · {r['领涨股']}{r['领涨股-涨跌幅']:+.1f}%"
    elif mode == 'fake':
        dv = dv_main
        bar_pct = min(r['总额'] / 2000 * 100, 100)
        bar = 'linear-gradient(90deg,#e08573,#a04030)'
        val_color = '#a04030'
        val = f"{r['留存率']:.1f}<span class='unit'>%</span>"
        meta = f"成交{r['总额']:.0f}亿 · 主力{r['净额']:+.1f}亿{active_meta(r)} · {r['领涨股']}{r['领涨股-涨跌幅']:+.1f}%"
    else:  # firm / lurk
        dv = dv_main
        bar_pct = min(r['留存率'] / 12 * 100, 100)
        bar = 'linear-gradient(90deg,#e6c762,#b8860b)'
        val_color = '#b8860b'
        val = f"+{r['留存率']:.1f}<span class='unit'>%</span>"
        meta = f"主力{r['净额']:+.1f}亿 · 成交{r['总额']:.0f}亿{active_meta(r)} · {r['领涨股']}{r['领涨股-涨跌幅']:+.1f}%"

    return f'''
    <div class="erow">
      <div class="erank">{i}</div>
      <div class="emain">
        <div class="eline"><span class="ename">{name}</span>{new_badge}{dv}{badge}
          <span class="echg" style="color:{chg_color}">{chg:+.2f}%</span></div>
        <div class="etrack"><div class="ebar" style="width:{bar_pct:.0f}%;background:{bar}"></div></div>
        <div class="emeta">{meta}</div>
      </div>
      <div class="eval" style="color:{val_color}">{val}</div>
    </div>'''


def empty_zone(msg):
    return f'<div class="lempty">— {msg} —</div>'


def page(kicker, title_html, sub, verdict, sections, footer):
    return f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<style>{CSS_BASE}</style></head>
<body>
  <div class="header">
    <span class="kicker">{kicker}</span>
    <div class="title">{title_html}</div>
    <div class="sub">{sub}</div>
  </div>
  <div class="verdict">💡 {verdict}</div>
  {sections}
  <div class="footer">{footer}</div>
</body></html>'''


def zone_rows(zone_df, med, mode, empty_msg, prev_names=None):
    """显示前N_PER_ZONE条; prev_names=昨日该区名单(set)用于NEW标记, None则全标NEW"""
    show = zone_df.head(N_PER_ZONE)
    rows = ''.join(
        build_row(i, r, med, mode, is_new=(prev_names is None or r['行业'] not in prev_names))
        for i, (_, r) in enumerate(show.iterrows(), 1))
    return rows or empty_zone(empty_msg)


def compute_quadrants(df):
    """四象限统计（图片p0与动画视频共用，数据逻辑单一来源）
    返回 dict: active/q1~q4/total/mood + 每区之最头条"""
    active = df[df['总额'] > 20].copy()
    chg, net = active['行业-涨跌幅'], active['净额']
    q1 = active[(chg > 0.3) & (net > 0)]
    q2 = active[(chg > 0.3) & (net < 0)]
    q3 = active[(chg < -0.3) & (net > 0)]
    q4 = active[(chg < -0.3) & (net < 0)]

    def top_of(qdf, sortcol, asc, sign):
        if len(qdf):
            t = qdf.sort_values(sortcol, ascending=asc).iloc[0]
            return f"{t['行业']} {sign}{abs(t[sortcol]):.1f}{'%' if sortcol == '留存率' else '亿'}"
        return '—'

    total = len(active)
    up_ratio = len(q1) / total * 100 if total else 0
    if up_ratio >= 50:
        mood = f"资金面健康：{len(q1)}/{total} 板块价涨钱进，多头主导"
    elif len(q4) / total >= 0.6:
        mood = f"资金面恶劣：{len(q4)}/{total} 板块价跌钱出，普跌行情，轻仓观望"
    else:
        mood = f"资金面分化：健康上涨仅{len(q1)}个，跌且流出{len(q4)}个，结构性行情"
    return {
        'active': active, 'q1': q1, 'q2': q2, 'q3': q3, 'q4': q4,
        'total': total, 'mood': mood,
        'tops': {
            'q1': top_of(q1, '净额', False, '+'),
            'q2': top_of(q2, '净额', True, ''),
            'q3': top_of(q3, '净额', False, '+'),
            'q4': top_of(q4, '净额', True, ''),
        },
    }


def gen_p0(df, date_cn, med):
    """市场概览页: 象限四宫格(大卡片) + 各区头条摘要"""
    qs = compute_quadrants(df)
    active, q1, q2, q3, q4 = qs['active'], qs['q1'], qs['q2'], qs['q3'], qs['q4']

    def qcard(cls, icon, label, sub, qdf, sortcol, asc, sign):
        if len(qdf):
            t = qdf.sort_values(sortcol, ascending=asc).iloc[0]
            head = f"{t['行业']} {sign}{abs(t[sortcol]):.1f}{'%' if sortcol=='留存率' else '亿'}"
        else:
            head = '—'
        return f'''<div class="qcard {cls}">
      <div class="qhead"><span class="qicon">{icon}</span><span class="qnum">{len(qdf)}</span></div>
      <div class="qlabel">{label}</div>
      <div class="qsub">{sub}</div>
      <div class="qfoot">之最：{head}</div>
    </div>'''

    cards = (
        qcard('h', '📈', '健康上涨', '价涨 + 主力流入', q1, '净额', False, '+') +
        qcard('w', '⚠️', '涨但流出', '价涨 + 主力撤离（背离）', q2, '净额', True, '') +
        qcard('l', '🕵️', '跌却流入', '价跌 + 主力逆势进场', q3, '净额', False, '+') +
        qcard('b', '📉', '跌且流出', '价跌 + 主力撤离（回避）', q4, '净额', True, '')
    )

    total = qs['total']
    mood = qs['mood']

    html = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<style>{CSS_BASE}
.qgrid {{ margin:36px 46px 0; display:grid; grid-template-columns:1fr 1fr; gap:26px; }}
.qcard {{ background:#fff; border:3px solid #e0d9c8; border-radius:24px; padding:36px 34px 30px;
  box-shadow:0 4px 18px rgba(0,0,0,0.05); }}
.qcard.h {{ border-color:#f0b8bc; background:linear-gradient(165deg,#fff 60%,#fdf1f2); }}
.qcard.w {{ border-color:#ecd9a0; background:linear-gradient(165deg,#fff 60%,#fdf8ea); }}
.qcard.l {{ border-color:#b8dfc2; background:linear-gradient(165deg,#fff 60%,#f0f9f2); }}
.qcard.b {{ border-color:#d8d4cc; background:linear-gradient(165deg,#fff 60%,#f6f5f2); }}
.qhead {{ display:flex; align-items:center; gap:14px; }}
.qicon {{ font-size:44px; }}
.qnum {{ font-size:88px; font-weight:900; line-height:1; letter-spacing:-2px; }}
.qcard.h .qnum {{ color:#dc143c; }} .qcard.w .qnum {{ color:#b8860b; }}
.qcard.l .qnum {{ color:#1d7a2f; }} .qcard.b .qnum {{ color:#888; }}
.qlabel {{ font-size:40px; font-weight:900; color:#1a1a1a; margin-top:14px; letter-spacing:2px; }}
.qsub {{ font-size:26px; color:#999; font-weight:600; margin-top:6px; }}
.qfoot {{ font-size:27px; font-weight:800; color:#555; margin-top:18px; padding-top:16px;
  border-top:1px dashed #e0d9c8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
</style></head>
<body>
  <div class="header">
    <span class="kicker">盘后情报局 · 资金意图矩阵</span>
    <div class="title">资金<span class="gold">全景图</span></div>
    <div class="sub">{date_cn} 收盘 ｜ {total}个活跃板块（成交&gt;20亿）按 价格×主力资金 分四象限</div>
  </div>
  <div class="verdict">💡 {mood}</div>
  <div class="qgrid">{cards}</div>
  <div class="footer">象限判据：涨跌幅±0.3% × 主力净额正负 ｜ 主力口径（超大单+大单，同花顺）｜ <span class="brand">盘后情报局</span> 每日16:00</div>
</body></html>'''
    return html


def zone_content(zkey, zones, date_cn, med, prev_zones):
    """四榜内容单一来源（图片p1-p4与动画视频共用，2026-09-26抽取）
    返回 dict: title_html / sub / verdict / section"""
    zdf = zones[zkey]
    pz = prev_zones and prev_zones.get(zkey)

    if zkey == 'bleed':
        rows = zone_rows(zdf, med, 'bleed', '今日无明显失血板块', pz)
        if len(zdf):
            t = zdf.iloc[0]
            verdict = f"失血最狠：<span class='green'>{t['行业']}</span>，每100元成交撤走{abs(t['留存率']):.0f}元（{t['净额']:.1f}亿）"
        else:
            verdict = "今日无显著失血板块，资金面平稳"
        section = f'''<div class="section">
    <div class="sec-title">🩸 抽血率排行<span class="tag warn">失血</span></div>
    <div class="sec-note">成交每100元被抽走多少，大小板块同尺度可比 ｜ ⚠背离=还在涨但钱在撤（拉高出货嫌疑）</div>
    {rows}
  </div>'''
        title_html = '资金<span class="green">失血榜</span>'
        sub = f'{date_cn} 收盘 ｜ 抽血率=净流出/成交额，越高失血越狠'
    elif zkey == 'fake':
        rows = zone_rows(zdf, med, 'fake', '今日无明显对倒板块', pz)
        if len(zdf):
            t = zdf.iloc[0]
            verdict = f"最大绞肉机：<span class='red'>{t['行业']}</span> 成交{t['总额']:.0f}亿，100元只留下{t['留存率']:.1f}元——涨是涨了，钱没留下"
        else:
            verdict = "今日无巨量对倒板块，涨幅含金量普遍较高"
        section = f'''<div class="section">
    <div class="sec-title">🎭 巨量不留钱<span class="tag warn">对倒</span></div>
    <div class="sec-note">涨幅&gt;0.8%、净流入为正，但留存率&lt;1.5%：天量换手后净额勉强为正，小心边拉边出 ｜ 红条=成交规模</div>
    {rows}
  </div>'''
        title_html = '对倒<span class="red">嫌疑榜</span>'
        sub = f'{date_cn} 收盘 ｜ 流入是假象：成交巨大但钱留不住'
    elif zkey == 'firm':
        rows = zone_rows(zdf, med, 'firm', '今日无三共振主攻板块，资金观望', pz)
        if len(zdf):
            t = zdf.iloc[0]
            verdict = f"最坚决资金在 <span class='red'>{t['行业']}</span>：每100元成交留下{t['留存率']:.0f}元（+{t['净额']:.1f}亿），买了不撒手"
        else:
            verdict = "今日无价涨+高留存+高能量的三共振板块，主线不明"
        section = f'''<div class="section">
    <div class="sec-title">💪 三共振主攻<span class="tag gold">价涨+钱进+锁仓</span></div>
    <div class="sec-note">涨幅≥0.5% + 净流入≥3亿 + 留存率≥3% + 板块量比≥{VR_FIRM}（今日成交/自身20日均额，放量确认）｜ 金条=留存率，越高越坚决</div>
    {rows}
  </div>'''
        title_html = '主攻<span class="gold">方向榜</span>'
        sub = f'{date_cn} 收盘 ｜ 按<b>留存率</b>排名：不看流入多少，看流入后<b>卖不卖</b>'
    else:  # lurk
        rows = zone_rows(zdf, med, 'lurk', '今日无潜伏吸筹信号', pz)
        if len(zdf):
            t = zdf.iloc[0]
            verdict = f"最隐蔽的吸筹：<span class='red'>{t['行业']}</span> 价格几乎没动（{t['行业-涨跌幅']:+.2f}%），资金却留下{t['留存率']:.1f}%（+{t['净额']:.1f}亿）——埋伏期特征"
        else:
            verdict = "今日无高留存潜伏板块，资金没有悄悄布局的动作"
        section = f'''<div class="section">
    <div class="sec-title">🕵️ 钱进价未动<span class="tag green">潜伏</span></div>
    <div class="sec-note">涨幅&lt;0.5% + 留存率≥4% + 成交≥{MIN_AMOUNT_LURK}亿 + 板块量比{VR_LURK_LO}~{VR_LURK_HI}（温和放量=悄悄建仓；爆量滞涨剔除去对倒榜看）｜ 金条=留存率</div>
    {rows}
  </div>'''
        title_html = '潜伏<span class="green">吸筹榜</span>'
        sub = f'{date_cn} 收盘 ｜ 主力埋伏期信号：资金进场，价格未动'

    return {'title_html': title_html, 'sub': sub, 'verdict': verdict, 'section': section}


# 各榜图片版页脚规则（前端图片保留；视频版不展示，规则存档DAILY_CONTENT.md）
ZONE_FOOTERS = {
    'bleed': '门槛：成交≥50亿·主力净流出≥3亿 ｜ 主力口径（超大单+大单）｜ <span class="brand">盘后情报局</span> 每日16:00',
    'fake': '门槛：成交≥100亿·涨幅&gt;0.8%·留存&lt;1.5% ｜ 主力口径（超大单+大单）｜ <span class="brand">盘后情报局</span> 每日16:00',
    'firm': '门槛：板块量比≥1.2（今日成交/自身20日均额）｜ 主力口径（超大单+大单）｜ <span class="brand">盘后情报局</span> 每日16:00',
    'lurk': '门槛：主力净流入≥3亿·留存≥4%·成交≥30亿·板块量比1.1~3.0 ｜ 主力口径（超大单+大单）｜ <span class="brand">盘后情报局</span> 每日16:00',
}
ZONE_KICKERS = {'bleed': '盘后情报局 · 资金意图矩阵 1/4', 'fake': '盘后情报局 · 资金意图矩阵 2/4',
                'firm': '盘后情报局 · 资金意图矩阵 3/4', 'lurk': '盘后情报局 · 资金意图矩阵 4/4'}


def gen_p1(zones, date_cn, med, prev_zones):
    zc = zone_content('bleed', zones, date_cn, med, prev_zones)
    return page(ZONE_KICKERS['bleed'], zc['title_html'], zc['sub'],
                zc['verdict'], zc['section'], ZONE_FOOTERS['bleed'])

def gen_p2(zones, date_cn, med, prev_zones):
    zc = zone_content('fake', zones, date_cn, med, prev_zones)
    return page(ZONE_KICKERS['fake'], zc['title_html'], zc['sub'],
                zc['verdict'], zc['section'], ZONE_FOOTERS['fake'])

def gen_p3(zones, date_cn, med, prev_zones):
    zc = zone_content('firm', zones, date_cn, med, prev_zones)
    return page(ZONE_KICKERS['firm'], zc['title_html'], zc['sub'],
                zc['verdict'], zc['section'], ZONE_FOOTERS['firm'])

def gen_p4(zones, date_cn, med, prev_zones):
    zc = zone_content('lurk', zones, date_cn, med, prev_zones)
    return page(ZONE_KICKERS['lurk'], zc['title_html'], zc['sub'],
                zc['verdict'], zc['section'], ZONE_FOOTERS['lurk'])


def main():
    date_cn, date_key = trading_date()
    # 板块量比历史缓存: 目标交易日未入库才全量刷新(约2分钟, 幂等)
    try:
        ensure_history_fresh(trade_date=date_key)
    except Exception as e:
        print(f'⚠ 板块历史刷新失败({e}), 量比降级')
    df = fetch_data()
    df, _ = merge_volume_ratio(df)
    active = df[df['总额'] > 20]
    med = float(active['能量'].median())
    n_vr = int(active['量比20'].notna().sum()) if '量比20' in active.columns else 0
    print(f'概念总数: {len(df)}, 活跃板块: {len(active)}(量比命中{n_vr}), 能量中位数: {med:.2f}亿/只, 交易日 {date_cn}')

    # 四区筛选 + 缓存 + NEW标记
    zones = select_zones(active, med)
    prev_zones = load_yesterday_zones(date_key)
    save_zones_cache(zones, date_key)
    for z in ZONE_NAMES:
        n_new = sum(1 for _, r in zones[z].head(N_PER_ZONE).iterrows()
                    if prev_zones is None or r['行业'] not in prev_zones.get(z, set()))
        print(f'  {z}: 候选{len(zones[z])}个, 显示前{min(len(zones[z]), N_PER_ZONE)}条, 其中NEW {n_new}条')

    from playwright.sync_api import sync_playwright
    # 2026-11-28: p1-p4四榜下线(成交量/净流入与板块容量相关, 信息量不足), 仅保留p0全景。
    # gen_p1~p4/zone_content/缓存逻辑保留未删, 如需恢复把四行加回pages即可。
    pages = [(f'matrix_p0_{date_key}', gen_p0(df, date_cn, med))]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={'width':1080,'height':1920}, device_scale_factor=2)
        for name, html in pages:
            hpath = os.path.join(OUT_DIR, f'{name}.html')
            with open(hpath,'w',encoding='utf-8') as f: f.write(html)
            pg = context.new_page()
            pg.goto(f'file://{hpath}')
            pg.wait_for_load_state('networkidle')
            r = pg.evaluate("""() => {
                const sels = ['.section','.qgrid'];
                let last = null;
                for (const s of sels) { const es=document.querySelectorAll(s); if(es.length) last=es[es.length-1]; }
                const footer = document.querySelector('.footer');
                return {lastBottom: last? Math.round(last.getBoundingClientRect().bottom):0,
                        footerTop: Math.round(footer.getBoundingClientRect().top),
                        scrollH: document.body.scrollHeight};
            }""")
            ok = r['lastBottom'] < r['footerTop'] and r['scrollH'] <= 1920
            png = os.path.join(OUT_DIR, f'{name}.png')
            pg.screenshot(path=png, full_page=False)
            pg.close()
            gap = r['footerTop'] - r['lastBottom']
            print(f'✓ {name}: {os.path.getsize(png)/1024:.0f}KB 溢出检测{"✓余量"+format(gap,".0f")+"px" if ok else "✗溢出"}')
        context.close(); browser.close()


if __name__ == '__main__':
    main()
