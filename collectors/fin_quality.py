#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个股盈利质量采集 + 持久缓存 (机会扫描财务维度, 2026-12-04)

数据源: akshare stock_financial_abstract (东财财务摘要), 单票约0.8秒。
字段验证 (2026-12-04打印核对):
  - 期间列降序排列(20260930最新在前), 值为float原始单位:
    净利润/现金流/商誉/净资产=元, 比率类(增长率/毛利率/资产负债率/净现比行)=%或倍数
  - 预计算行"经营活动净现金/归属母公司的净利润"在净利<0的期间为NaN(欧菲光实测),
    故净现比自行用 经营现金流量净额/归母净利润 计算, 负值口径自己控制

输出字段 (取最新报告期):
  np_attr      归母净利润(元)
  ocf          经营现金流量净额(元)
  cash_ratio   净现比 = ocf/np_attr, 仅np_attr>0时计算; np_attr<=0 → None(亏损无比率意义)
  np_yoy       归母净利润同比增速(%)
  gross_margin 毛利率(%)
  debt_ratio   资产负债率(%)
  gw_ratio     商誉/净资产(%), 任一缺失 → None
  period       报告期 YYYYMMDD

缓存: data/stock_fin_quality.json (数据文件, git不提交), TTL 90天(财务数据季度更新)。

用法:
    from collectors.fin_quality import get_or_fetch_fin_quality
    fq = get_or_fetch_fin_quality(['600519', ...])   # {code: {...}} 失败的code不在返回中
"""
import os, json, time
from datetime import datetime
for k in ['HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy']:
    os.environ.pop(k, None)

_ROOT = os.path.expanduser('~/stock-analysis-pro')
CACHE_FILE = os.path.join(_ROOT, 'data', 'stock_fin_quality.json')
FQ_TTL_DAYS = 90

_ROWS = {
    '归母净利润': 'np_attr',
    '经营现金流量净额': 'ocf',
    '归属母公司净利润增长率': 'np_yoy',
    '毛利率': 'gross_margin',
    '资产负债率': 'debt_ratio',
    '商誉': '_goodwill',
    '股东权益合计(净资产)': '_equity',
}


def _load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    tmp = CACHE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, CACHE_FILE)


def _days_since(updated):
    try:
        return (datetime.now() - datetime.strptime(str(updated), '%Y%m%d')).days
    except ValueError:
        return 10 ** 6


def _fetch_one(code):
    """东财财务摘要 → 最新报告期盈利质量dict; 失败抛异常"""
    import akshare as ak
    import pandas as pd
    df = ak.stock_financial_abstract(symbol=code)
    periods = [c for c in df.columns if str(c).isdigit()]
    if not periods:
        raise ValueError('无期间列')
    idx = df.set_index('指标')
    raw = {}
    period = None
    for row_name, key in _ROWS.items():
        if row_name not in idx.index:
            raw[key] = None
            continue
        r = idx.loc[row_name]
        if isinstance(r, pd.DataFrame):     # 同名多行取第一行
            r = r.iloc[0]
        for p in periods:                   # 期间降序, 取最新非NaN
            v = r.get(p)
            if pd.notna(v):
                raw[key] = float(v)
                if key == 'np_attr' and period is None:
                    period = p
                break
        else:
            raw[key] = None
    if period is None:
        period = periods[0]
    np_attr, ocf = raw.get('np_attr'), raw.get('ocf')
    cash_ratio = None
    loss = False
    if np_attr is not None:
        if np_attr > 0 and ocf is not None:
            cash_ratio = round(ocf / np_attr, 2)
        elif np_attr <= 0:
            loss = True
    # v3硬筛(2026-12-17, OPPORTUNITY_SCAN_DESIGN §9.4): 最近年报净现比 —
    # 净现比"最新报告期 OR 最近年报"二选一通过, 对冲单季现金流季节波动误杀
    cash_ratio_ann = None
    ann_period = None
    for p in periods:                        # 期间降序, 找最近1231年报期
        if str(p).endswith('1231'):
            ann_period = p
            break
    if ann_period is not None:
        ann_np = ann_ocf = None
        for row_name, key in (('归母净利润', 'np_attr'), ('经营现金流量净额', 'ocf')):
            if row_name not in idx.index:
                continue
            r = idx.loc[row_name]
            if isinstance(r, pd.DataFrame):
                r = r.iloc[0]
            v = r.get(ann_period)
            if pd.notna(v):
                if key == 'np_attr':
                    ann_np = float(v)
                else:
                    ann_ocf = float(v)
        if ann_np is not None and ann_np > 0 and ann_ocf is not None:
            cash_ratio_ann = round(ann_ocf / ann_np, 2)
    gw, eq = raw.get('_goodwill'), raw.get('_equity')
    gw_ratio = round(gw / eq * 100, 1) if (gw and eq and eq > 0) else None
    return {
        'np_attr': np_attr, 'ocf': ocf,
        'cash_ratio': cash_ratio, 'loss': loss,
        'cash_ratio_ann': cash_ratio_ann, 'ann_period': ann_period,
        'np_yoy': raw.get('np_yoy'), 'gross_margin': raw.get('gross_margin'),
        'debt_ratio': raw.get('debt_ratio'), 'gw_ratio': gw_ratio,
        'period': period,
    }


def get_or_fetch_fin_quality(codes, verbose=True):
    """缓存命中直接用, 未命中/超90天重抓。返回 {code: dict}, 失败code不在返回中。"""
    cache = _load_cache()
    out, need = {}, []
    for code in codes:
        ent = cache.get(code)
        if (ent and ent.get('period') and _days_since(ent.get('updated', '')) <= FQ_TTL_DAYS
                and 'cash_ratio_ann' in ent):   # v3: 旧缓存缺年报净现比字段视为过期重抓
            out[code] = {k: v for k, v in ent.items() if k != 'updated'}
        else:
            need.append(code)
    if need:
        if verbose:
            print(f'  盈利质量: 缓存命中{len(out)} 待抓{len(need)} (TTL {FQ_TTL_DAYS}天)')
        for code in need:
            try:
                fq = _fetch_one(code)
            except Exception as e:
                if verbose:
                    print(f'    ⚠️ {code} 盈利质量抓取失败(降级): {e}')
                fq = None
            if fq:
                fq_out = dict(fq, updated=time.strftime('%Y%m%d'))
                cache[code] = fq_out
                out[code] = fq
            time.sleep(0.2)
        _save_cache(cache)
    return out


if __name__ == '__main__':
    import sys
    codes = sys.argv[1:] or ['600519', '002456']
    res = get_or_fetch_fin_quality(codes, verbose=True)
    for c, v in res.items():
        print(c, json.dumps(v, ensure_ascii=False))
