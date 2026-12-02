#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场温度计独立样板 (MARKET_REGIME_DESIGN.md §四)

用法:
    python3 scripts/market_regime_sample.py                 # 当日检测(文本+HTML)
    python3 scripts/market_regime_sample.py --replay 25     # 回放最近25个交易日
    python3 scripts/market_regime_sample.py --html          # 强制生成HTML样板

输出: cache/market_regime_sample.html (确认视觉效果后集成daily_report模板)
"""
import os, sys, argparse
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from analysis.market_regime import build_series, detect_day, format_text  # noqa: E402

OUT_HTML = os.path.join(_ROOT, 'cache', 'market_regime_sample.html')

LEVEL_STYLE = {
    'alert': ('#c0392b', '🔴'),
    'warn': ('#b7791f', '🟡'),
    'info': ('#2c6fbb', '🔵'),
}
PLAYBOOK_STYLE = {
    'panic': ('#8e2f22', '恐慌宣泄'),
    'ignition': ('#1e7a3c', '底部点火'),
    'euphoria': ('#b7791f', '顶部亢奋'),
    'bleed': ('#4a5568', '阴跌失血'),
    'multi': ('#7b3fa0', '多信号切换'),
}


def render_html(results):
    """results: 按日期升序的detect_day结果列表"""
    parts = ['''<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f5f6f8;margin:0;padding:24px;color:#222}
.card{background:#fff;border-radius:12px;padding:18px 22px;margin-bottom:14px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.quiet{color:#8a919e;padding:10px 22px;font-size:14px}
.date{font-size:17px;font-weight:700;margin-bottom:8px}
.pb{display:inline-block;color:#fff;border-radius:6px;padding:3px 12px;font-size:14px;font-weight:600;margin-bottom:8px}
.ptext{font-size:14px;color:#444;margin:4px 0 10px;line-height:1.6}
.sig{font-size:14px;line-height:1.7;margin:3px 0}
.fam{color:#8a919e;font-size:12px;margin-right:4px}
h1{font-size:20px}
.note{color:#8a919e;font-size:13px;margin-bottom:16px}
</style></head><body>
<h1>🌡 市场温度计 · 状态切换检测（样板）</h1>
<div class="note">纯规则8信号族+共振剧本；无触发日静默一行。阈值见 analysis/market_regime.py TH常量区。</div>''']
    for r in results:
        if r['quiet']:
            parts.append(f'<div class="card quiet">{r["date"]}　无状态切换信号</div>')
            continue
        parts.append('<div class="card">')
        parts.append(f'<div class="date">{r["date"]}</div>')
        if r['playbook']:
            color, label = PLAYBOOK_STYLE.get(r['playbook'], ('#555', r['playbook']))
            parts.append(f'<span class="pb" style="background:{color}">⚡ {label}</span>')
            parts.append(f'<div class="ptext">{r["playbook_text"]}</div>')
        for s in r['signals']:
            color, icon = LEVEL_STYLE.get(s['level'], ('#555', '·'))
            parts.append(
                f'<div class="sig"><span style="color:{color};font-weight:600">{icon} {s["name"]}</span>'
                f'<span class="fam">[{s["family"]}]</span><br>'
                f'<span style="color:#444">{s["detail"]}</span></div>')
        parts.append('</div>')
    parts.append('</body></html>')
    with open(OUT_HTML, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    return OUT_HTML


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--replay', type=int, default=0, metavar='N')
    ap.add_argument('--html', action='store_true')
    args = ap.parse_args()

    rows = build_series(verbose=True)
    state = {}
    results = []
    for i in range(len(rows)):
        res, state = detect_day(rows, i, state)
        results.append(res)

    if args.replay:
        show = results[-args.replay:]
    else:
        show = results[-1:]
    for r in show:
        print()
        print(format_text(r))

    p = render_html(results)
    print(f'\n[html] {p}')


if __name__ == '__main__':
    main()
