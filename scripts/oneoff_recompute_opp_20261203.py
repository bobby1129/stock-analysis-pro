#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性验证脚本 (2026-12-04): 只重算指定日期复盘报告的"🔭新机会扫描"区块并拼回原HTML。

用途: 机会扫描新增盈利质量字段(净现比/毛利率/净利同比/负债率/商誉红旗, collectors/fin_quality.py)
后的局部验证。严禁全量重跑报告 (用户红线)。

做法:
  1. 候选与行情字段复用落盘 cache/review_history/20261203.json (价格/涨幅/p60)
     + 原HTML chips回补 (换手/量比/市值/PE/入池次数/首推涨幅) — 行情是当日口径, 不重抓实时
  2. 新增 fin 字段走 collector 实抓 (财务报告期数据, 补跑当日抓取口径一致)
  3. LLM 重判 (prompt变更→hash失效, 设计预期) + watchlist限额 + 排序 (同attach_opportunity逻辑)
  4. 历史watchlist战绩表沿用原HTML (落盘无此数据, 且与本次改动无关)
  5. 单独渲染机会扫描section → 字符串替换拼回原HTML, 输出 *_fixed.html

用法: python3 scripts/oneoff_recompute_opp_20261203.py
"""
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

DATE = "20261203"
SRC_HTML = os.path.join(BASE, "cache", f"review_report_{DATE}_1840.html")
OUT_HTML = os.path.join(BASE, "cache", f"review_report_{DATE}_fixed.html")
HIST_JSON = os.path.join(BASE, "cache", "review_history", f"{DATE}.json")


def parse_html_chips(html):
    """从原HTML每个opp-row解析行情chips, 返回 {name: {...}}"""
    out = {}
    # 每个候选块: opp-name 到下一个 opp-row/details 结束
    blocks = re.split(r'<div class="opp-row">', html)
    for b in blocks[1:]:
        m = re.search(r'<span class="opp-name">([^<]+)', b)
        if not m:
            continue
        name = m.group(1).strip()
        d = {}
        pats = {
            "turnover": r"换手 <b>([-\d.]+)%",
            "volume_ratio": r"量比 <b>([-\d.]+)",
            "total_mv": r"市值 <b>(\d+)亿",
            "pe": r"PE <b>(\d+)",
            "times": r"第(\d+)次入池",
            "since_first_pct": r"首推以来([+-][\d.]+)%",
        }
        for k, p in pats.items():
            mm = re.search(p, b)
            if mm:
                d[k] = float(mm.group(1)) if k != "times" else int(mm.group(1))
        out[name] = d
    return out


def extract_section_bounds(html):
    """返回原HTML中机会扫描section的(start, end)字符位置
    ⚠️ CSS注释里也有"🔭 新机会扫描"字样, 必须用section-title div定位 (2026-12-04踩坑)"""
    title_idx = html.find('<div class="section-title">🔭 新机会扫描')
    if title_idx < 0:
        raise RuntimeError("原HTML未找到机会扫描section")
    start = html.rfind('<div class="section">', 0, title_idx)
    # section结束: 下一个 "💰 概念板块 TOP10" section 的开始
    next_title = html.find('💰 概念板块 TOP10', title_idx)
    if next_title < 0:
        raise RuntimeError("未找到下一section(概念板块)")
    end = html.rfind('<div class="section">', 0, next_title)
    return start, end


def extract_perf_html(html):
    """原HTML的历史watchlist战绩表 (拼回时保留)"""
    m = re.search(r'<div class="opp-perf">.*?</div>\s*</div>', html, re.S)
    if not m:
        return ""
    s = m.group(0)
    # opp-perf内含table, 上面正则在第一个</div></div>截断可能不含完整table, 用更稳妥方式:
    start = html.find('<div class="opp-perf">')
    if start < 0:
        return ""
    note = html.find('<div class="opp-note">', start)
    return html[start:note].rstrip()


def main():
    from analysis.opportunity_scan import (
        _judge_one, _load_cache, MAX_WATCHLIST, MAX_WATCHLIST_EXTREME)

    rec = json.load(open(HIST_JSON, encoding="utf-8"))
    scan0 = rec.get("opportunity_scan") or {}
    cands = scan0.get("candidates") or []
    if not cands:
        raise RuntimeError("落盘无候选")
    extreme_day = bool(scan0.get("extreme_day"))

    html = open(SRC_HTML, encoding="utf-8").read()
    chips = parse_html_chips(html)
    print(f"HTML chips解析: {len(chips)}票 → {list(chips.keys())}")

    # 1. 回补行情字段 + 2. 财务字段
    from collectors.fin_quality import get_or_fetch_fin_quality
    fq = get_or_fetch_fin_quality([c["code"] for c in cands], verbose=True)
    for c in cands:
        h = chips.get(c.get("name", ""), {})
        for k in ("turnover", "volume_ratio", "total_mv", "pe"):
            if c.get(k) is None and h.get(k) is not None:
                c[k] = h[k]
        if h.get("times"):
            c["times"] = h["times"]
        if h.get("since_first_pct") is not None:
            c["since_first_pct"] = h["since_first_pct"]
        if c["code"] in fq:
            c["fin"] = fq[c["code"]]
        print(f"  {c['name']}({c['code']}): fin={json.dumps(c.get('fin'), ensure_ascii=False) if c.get('fin') else '缺失'}")

    # 3. LLM重判 (缓存hash失效自然重算)
    cache = _load_cache(DATE)
    degraded = False
    for c in cands:
        c["_date"] = DATE
        judge = _judge_one(c, cache, verbose=True)
        if judge is None:
            degraded = True
        c["judge"] = judge
        c.pop("_date", None)

    # watchlist限额 + 排序 (同attach_opportunity)
    cap = MAX_WATCHLIST_EXTREME if extreme_day else MAX_WATCHLIST
    wl = sorted([c for c in cands if (c.get("judge") or {}).get("action") == "watchlist"],
                key=lambda c: -(c["judge"].get("score") or 0))
    for c in wl[cap:]:
        c["judge"]["action"] = "observe"
        c["judge"]["capped_from"] = "watchlist"
    order = {"watchlist": 0, "observe": 1, "skip": 2}
    cands.sort(key=lambda c: (
        order.get((c.get("judge") or {}).get("action"), 3),
        -((c.get("judge") or {}).get("score") or 0),
        0 if c["source"] == "new_top50" else 1,
        -(c.get("amount") or 0),
    ))

    # 4. 渲染section (从主模板提取机会扫描块, 包一层最小上下文)
    tpl_src = open(os.path.join(BASE, "templates", "review_report.html"), encoding="utf-8").read()
    t0 = tpl_src.find("{# ── 🔭 新机会扫描")
    t1 = tpl_src.find("{# ── 概念主力资金净流入 TOP10 ── #}", t0)
    block = tpl_src[t0:t1]
    from jinja2 import Environment, BaseLoader, select_autoescape
    env = Environment(loader=BaseLoader(), autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    data = {"opportunity_scan": {"date": DATE, "candidates": cands,
                                 "extreme_day": extreme_day, "watchlist_cap": cap},
            "opportunity_degraded": degraded}
    section_html = env.from_string(block).render(data=data)

    # 战绩表沿用原HTML (插到opp-note前)
    perf_html = extract_perf_html(html)
    if perf_html and '<div class="opp-note">' in section_html:
        section_html = section_html.replace('<div class="opp-note">', perf_html + '\n<div class="opp-note">', 1)

    # 5. 拼回
    start, end = extract_section_bounds(html)
    new_html = html[:start] + section_html.strip() + "\n\n" + html[end:]
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(new_html)
    print(f"\n✅ 输出: {OUT_HTML}")
    print(f"   原文件大小 {len(html)} → 新 {len(new_html)}")
    for c in cands:
        j = c.get("judge") or {}
        fin = c.get("fin") or {}
        print(f"  [{j.get('action')}] {c['name']} score={j.get('score')} "
              f"净现比={fin.get('cash_ratio')} 亏损={fin.get('loss')} "
              f"毛利率={fin.get('gross_margin') and round(fin['gross_margin'],1)} "
              f"同比={fin.get('np_yoy') and round(fin['np_yoy'],1)}")


if __name__ == "__main__":
    main()
