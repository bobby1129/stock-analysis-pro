# 新机会扫描 (Opportunity Scan) 设计文档

状态: **已确认, 实现中** (2026-11-18)
定位: 每日复盘报告新板块 —— 以短期信号为导火索，梳理个股逻辑，最终筛选长期值得投资的票。**短期信号 + 长期价值** 双维度。

## 一、目标

现有复盘报告只对**持仓票**做LLM逻辑验证(thesis校验, llm_interpret.py)。本模块对**未持仓的机会票**做反向工作: 从每日两类异动信号中入池，梳理"为什么放量/进榜"，并叠加长期价值评估，输出可操作建议(进自选/观察/放弃)。

## 二、入池规则 (每日上限15只)

### A. 新进TOP50 (优先, 最多10只)
- 口径沿用 generate_new_top50.py: 当日成交额TOP50 且 **近5个交易日都没进过榜** (取近5个缓存日top50并集对比, cache_dates.py 日期指针)。
- 不做硬剔除(2026-11-18决议): 金融权重票(如东方财富)也收进池, 交给LLM判skip, 避免关键词误杀。
- 不足10只按实际数量, 不补位到B类。

### B. 点火首放低位股 (补满至15只)
- 数据源: 当日 `output/daily_content/ignition_data_YYYYMMDD.json` (点火雷达已落盘)。
- 条件: `vol_tag == '首放'` 且 `p60 <= 50` (60日价格分位, 低位定义; 阈值待确认30/50)。
- 顺序: 按事件卡片排名 **top1事件往前取**, 同事件内按 p60 升序。
- 与A类去重(同票只保留A类身份)。

### 量级实测 (2026-11-17)
- 新进TOP50: 4只 (剔东方财富后3只)
- 点火TOP5事件内首放且p60≤50: 4只
- 合计约 **7只/天**, 远低于15上限; 极端行情日会顶到上限, 由优先级规则截断。

## 三、数据富化

| 字段 | A类(新进TOP50) | B类(点火首放) | 来源 |
|---|---|---|---|
| 名称/代码/成交额 | ✅缓存已有 | ✅已有 | stock_amount_cache / ignition_data |
| 涨幅/PE/PB/市值/换手 | 需补 | 部分需补 | 腾讯 tencent_detail (qt.gtimg.cn, 批量1请求) |
| p60/p250位置分位 | 需补 | ✅已有 | tencent_kline 250日 + calc_price_percentile |
| 主营/概念标签 | 需补 | ✅已有 | data/stock_business_map.json (TTL 180天缓存, 缺失走F10) |
| 公告/新闻标题 | 需抓 | 需抓 | 东财 np-anotice-stock 接口 + Google News RSS (proxy) |

**红线**: 成交额只走腾讯实时 index37 或缓存, 严禁 tencent_kline/sina_kline 的 volume 冒充; K线备源只吃 close/volume (AGENTS.md 勿扩散红线)。

## 四、LLM 判定 (轻量版起步)

复用 `llm_interpret.py` 基建: `_call_llm_json` / qwen3.6-flash / temperature=0 / config读key / scheme拼接 / 当日缓存。

每只票一次调用 (不抓正文, 只用标题级信息):
- 输入: 行情快照(涨幅/量比/换手/p60/PE/PB/市值) + 主营(F10) + 概念标签 + 所属点火事件名(如有) + 公告/新闻标题(≤8条)
- 输出 JSON:
  - `catalyst`: 催化归因 (announcement/news/none=纯资金) + 一句话摘要
  - `signal_quality`: 短期信号质量 (strong/medium/weak) —— 放量位置、是否一字板买不进、连板高度
  - `value_rating`: 长期价值评级 (high/medium/low/unclear) —— 行业空间、主营竞争地位、估值合理性
  - `value_logic`: 长期逻辑一句话 (value_rating=high/medium 必填)
  - `action`: **watchlist(进自选) / observe(观察) / skip(放弃)** + 理由一句话
  - action规则: signal_quality≥medium 且 value_rating≥medium → watchlist; 单边好 → observe; 双弱 → skip
- 失败降级: 单票LLM失败输出纯数据行, 不阻塞整体 (同 llm_interpret 模式)。

### Token 估算
每只约 1.5~2k input + 300 output → 15只/天 ≈ **25~35k tokens/天** (flash级, 每天<1分钱)。

### 二期 (暂不做)
action=watchlist 的票二次深挖: 抓公告PDF/新闻正文, 输出深度逻辑报告。每天仅2~4次调用。等一期跑稳后再上。

## 五、工程挂载

- 新文件 `analysis/opportunity_scan.py`:
  - `collect_candidates(date)` → 入池列表(A+B, 含富化数据)
  - `scan(date, verbose)` → LLM判定 + 缓存 `cache/review_history/opportunity_cache_YYYYMMDD.json` (输入hash不变0调用, 同llm_interpret模式)
- `plans/daily_report.py` run() 新增 **7f步** (7e极端行情后、8落盘前), 失败降级不阻塞。
- 落盘: review_history JSON 新增 `opportunity_scan` 字段 (候选+判定), 同日重跑保留已填非空。
- 模板: 新增 **🔭 新机会扫描** 板块, 位置在持仓/自选之后、指引之前; 按 action 分组排序 (watchlist 置顶红色高亮, skip 折叠); 每票一行: 名称(代码) | 信号来源标签(新进TOP50/点火首放) | 催化 | 价值评级 | 建议。
- 依赖顺序: 需在点火雷达(15:35 cron)与 stock_amount 缓存生成之后跑 —— 复盘cron 18:30 满足; 手动补跑若当日点火数据缺失, B类降级为空, 只出A类。

## 六、已确认决议 (2026-11-18)

1. 低位阈值: **p60 ≤ 50** (宽口径, 位置好坏交给LLM在signal_quality里评)。
2. 金融权重票: **不硬剔**, 收进池交给LLM判skip (避免关键词误杀)。
3. watchlist 票: **只提示, 不自动写入**自选股文件, 报告里标注人工加。

## 七、v2 升级 (2026-11-19, 针对"输出太粗不易判断"的五项改善)

一期实跑问题: watchlist通胀(9只里7只⭐, LLM判medium过松无区分度)、文字重复数字缺失、无买入条件、无跨天记忆、不看大盘脸色。v2 对应五改:

### A. 强制排名 + watchlist限额
- LLM 每票新增 **score(0-100综合分)**: 信号质量0-40 + 长期价值0-40 + 位置/当日量价配合0-20 (rubric写入prompt)。
- Python侧对 action=watchlist 的票按 score 降序, **每日限额≤3只** (极端行情日≤2只), 超额的降级 observe 并标 `capped_from: watchlist`。
- 排序: action组内按 score 降序。限额在Python侧执行(LLM逐票独立判定无法感知全局), LLM的action规则兜底保留。

### B. 数据行替代文字堆 (模板层)
- 每票一行关键数字chips: 涨幅/换手/量比/市值/PE/p60分位 (富化数据已有, 只是没展示)。
- LLM文字压缩: catalyst.summary + reason 各一句话, value_logic 一句话; 不再三段重复。

### C. 买入条件 entry_trigger
- LLM 新增输出 `entry_trigger`: 明确的下一步动作条件(如"缩量回踩MA10企稳介入"/"放量突破X元追"), watchlist/observe 必填, skip 可空。≤40字。

### D. 跨天追踪 + 历史watchlist战绩
- 富化新增现价(price, 腾讯index3, 已打印验证000977=47.04); review_history落盘候选增加 `price` 字段。
- 扫描时回看近20个交易日落盘记录: 每票标注 `times`(第N次入池) / `first_date` / `since_first_pct`(首推以来涨跌%), 模板显示"第N次入池·首推以来+X%"。
- 汇总 **历史watchlist战绩**: 近20日所有曾判watchlist的票(不含当日), 批量拉现价对比首推价 → win/total胜率 + 平均涨幅 + 逐票明细(模板小表)。旧记录无price的跳过。
- 注意: 战绩只用"首推日价格→今日价格", 不取中间路径; 首推价缺失(旧数据)不计入分母。

### E. 大盘环境门控
- 7f在7e(极端行情)之后运行, 读 `result.extreme.triggered`: 触发日 watchlist限额 3→2, 板块头部加"⚠️极端行情日, 信号打折"标注。

### 兼容性
- prompt变更 → input_hash变化 → 旧缓存自然失效重判(缓存按hash匹配, 无需迁移)。
- 旧落盘记录无price字段: 跨天追踪降级(只显示入池次数, 不算涨幅)。
- LLM失败降级不变(纯数据行); 新增字段解析失败给默认值(score=0→排最后, entry_trigger空)。

## 八、财务质量维度 (2026-12-04)

一期价值判定只有行情面(PE/PB/市值/位置)+主营+新闻标题, 缺盈利质量维度。新增**净现比/毛利率/净利同比+负债率/商誉红旗**, 抓"纸面利润 vs 真金白银"背离。

### 数据源与口径
- `collectors/fin_quality.py` — akshare `stock_financial_abstract`(东财财务摘要), 单票约0.8秒, ≤15只/天约12秒。持久缓存 `data/stock_fin_quality.json` TTL 90天(财务数据季度更新, git不提交)。
- 字段(取最新报告期, 期间列降序第一列): `np_attr`归母净利润(元) / `ocf`经营现金流量净额(元) / `cash_ratio`净现比 / `np_yoy`归母净利同比(%) / `gross_margin`毛利率(%) / `debt_ratio`资产负债率(%) / `gw_ratio`商誉÷净资产(%) / `period`报告期YYYYMMDD。
- **净现比口径**(2026-12-04确认): 用 **经营现金流/归母净利润**(现金含量比, ≥1利润有现金支撑), 不用倒数。⚠东财预计算行"经营活动净现金/归属母公司的净利润"在净利<0期间为NaN(欧菲光实测), 故自行计算控制负值口径: 净利≤0 → `loss=True`+cash_ratio=None(亏损时比率无意义); 净利>0但现金流<0 → 比率为负, 展示⚠"现金流为负"(最有价值信号)。
- 毛利率跨行业绝对值不可比(白酒90% vs 制造20%都正常), prompt明确要求LLM结合主营所处行业判断, 不设固定阈值。
- 红旗阈值: 负债率>70%⚠️ / 商誉净资产比>30%⚠️ / 净现比<1橙色提示。正常票不显示负债率/商誉chip(降噪)。

### 接入点
- `_enrich()` 增 `c["fin"]` 字段(采集失败降级留空不阻塞); review_history `_extract_opportunity` 落盘含fin(跨天可查当期财务快照)。
- prompt行情快照后新增【财务质量】行(`_fmt_fin`格式化), value_rating rubric加"盈利质量与成长性"考量; prompt变更→旧缓存hash失效自然重判。
- 模板chips行追加: 净现比(负值红色⚠/＜1橙色)/净利同比(红涨绿跌)/毛利率/负债率⚠️/商誉⚠️/亏损⚠️(带报告期如26Q3)。
- ⚠模板坑(2026-12-04踩): jinja内 `"{:+.0f}%" % x` 报incomplete format, `%%`转义报not all arguments converted, 须用 `"{:+.0f}%".format(x)`(与既有"%.1f" % x坑不同——带%字面量的format串在jinja中只能用.format不能用%运算符)。

### 局部重算验证(不全量重跑)
`scripts/oneoff_recompute_opp_20261203.py` — 只重算指定日期报告的机会扫描section拼回原HTML(输出*_fixed.html): 候选/价格/p60复用落盘review_history, 换手/量比/市值/PE/入池次数从原HTML chips正则回补(行情是当日口径不重抓), fin走collector实抓(报告期数据补跑口径一致), LLM重判+限额+排序同attach_opportunity逻辑, 历史战绩表沿用原HTML。⚠section定位必须用`<div class="section-title">🔭 新机会扫描`(CSS注释里也有同名字样, 用纯文本定位会错切出3个区块)。
12-03实跑效果: 普源精电73→55分(watchlist→observe, 净现比-0.67现金流为负), 英方软件58→37(watchlist→observe, 亏损), 神州数码三红旗全亮(净现比-3.50/负债率83%/毛利率3%); 方正科技(净利同比+276%)/长飞光纤(+1205%)升入watchlist。
