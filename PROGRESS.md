
## ✅ 机会扫描v2：强制排名+数字chips+买入条件+跨天战绩+极端门控 (2026-11-19)

- 动机: 一期实跑输出"太粗不易判断"(用户反馈)。诊断五点: ①watchlist通胀(11-19日9只里7只⭐, 无区分度) ②三段LLM文字互相重复、已采集的换手/量比/市值/PE没展示 ③止步于"进自选"无买入条件 ④无跨天记忆(同票反复入池不标注、推荐质量无从校准) ⑤极端行情日照常推票不打折。
- 设计先行: `OPPORTUNITY_SCAN_DESIGN.md` §七 v2升级(五改A-E), 用户确认"先按建议改, 明天看完再说"。
- A. 强制排名+限额: LLM新增score(0-100, rubric=信号0-40+价值0-40+位置量价0-20写入prompt; prompt同时收紧strong判据"必须稀缺"); Python侧watchlist按score降序限额≤3只(极端日≤2), 超额降observe标`capped_from`, 排序改action组内score降序。
- B. 数字chips: 富化新增price(腾讯index3, 已打印验证000977=47.04对昨收51.27); 模板每票一行chips(涨幅红绿/换手/量比/市值/PE/p60分位); reason与value_logic合并为一行。
- C. 买入条件: LLM新增`entry_trigger`(≤40字可执行条件, 禁止"逢低买入"空话), 模板蓝色🎯条展示。
- D. 跨天追踪+战绩: review_history落盘候选含price; `_annotate_track`回看近20交易日标times/first_date/since_first_pct(模板"第N次入池·首推以来+X%"); `_watchlist_performance`输出历史watchlist战绩表(首推价→现价, 胜率+均幅+逐票明细), 旧记录无price自动跳过。
- E. 极端门控: 7f读`result.extreme.triggered`, 触发日限额3→2 + 板块头部橙色banner"极端行情日信号打折"。
- 实测(11-19缓存重判): 9只票score分布35~73有区分度; 7只watchlist被限额压到3只(华天73/易天73/耐科73), 洛阳钼业68、浪潮65等降observe标"限额降级"; entry_trigger全部具体可执行("缩量回踩MA10企稳介入"等)。模板冒烟三种数据(v2全字段/旧结构无score/空)渲染通过, 浏览器快照核对chips/战绩表/banner无误。
- 修复: v2模板初版误用`"%.1f".format(x)`(Jinja2输出字面量, PROGRESS 11-18已记录过同类坑), 改`"%.1f" % x`; `perf.items`撞dict内置方法改`perf['items']`; chips字段加`is defined`防御旧数据。
- 文档同步: OPPORTUNITY_SCAN_DESIGN.md §七 / AGENTS.md(新增机会扫描v2条目+模板坑记录)。
- 待观察: 明日(11-20)18:30 cron首跑v2, 验证限额/score区分度/entry_trigger质量; 战绩表需积累带price的落盘数据后才有内容。

## ✅ 新机会扫描上线：短期信号×长期价值 (2026-11-18)

- 动机: 复盘报告只对持仓票做thesis验证, 用户提出对点火首放/新进TOP50的低位股也梳理逻辑寻找新机会——短期信号为导火索, 最终找长期值得投资的票。
- 设计文档 `OPPORTUNITY_SCAN_DESIGN.md`(先文档后实现, 用户确认三项决议: 低位阈值宽口径p60≤50 / 金融权重票不硬剔交LLM判 / watchlist只提示不自动写入自选)。
- 新增 `analysis/opportunity_scan.py`: 入池≤15只(A类新进TOP50≤10优先 + B类点火首放低位补足, 事件top1往前取) → 富化(腾讯批量实时+K线分位+主营缓存+公告/新闻标题) → 每票一次轻量LLM判定(catalyst/signal_quality/value_rating/value_logic/action, watchlist规则兜底校验) → 当日缓存。
- 挂载: daily_report.run() 7f步(7e极端行情后、8落盘前, 失败降级不阻塞); review_history落盘opportunity_scan字段(精简结构); 模板🔭板块插自选股后概念板块前(watchlist/observe逐票+skip折叠)。
- 11-17数据实测: 8只入池(A类4+B类4), 判定5 watchlist(中能电气/华丰科技/东方财富/冠石科技/容大感光) + 1 observe(长华化学, 业绩下滑长期逻辑存疑) + 2 skip(东方海洋/冰山冷热, 高位巨量换手纯题材)——skip票位置风险被正确识别。耗时约2分钟, token在预估内(25~35k/天)。
- 修复: 模板`"%.0f".format`在Jinja2中输出字面量, 改`"{:.0f}".format`(与模板内既有`"{:+.2f}%".format`风格一致)。
- 文档同步: AGENTS.md(报告要求节) / OPPORTUNITY_SCAN_DESIGN.md。

## ✅ 新进TOP50口径升级：近5日未进榜才算新进 (2026-11-06)

- 动机: 旧口径只对比昨日缓存，成交额在榜边徘徊的票一会进一会出、反复被报"新进"，信息价值低；一直不在榜的票进榜才有意义（用户提出）。
- `scripts/daily_content/generate_new_top50.py`: `fetch_yesterday_top50_codes` 改为取**近5个交易日缓存的top50并集**（RECENT_DAYS=5，复用cache_dates日期指针，缺日自动跳过、长假无需干预）；HTML副标题改"近5日首次进入成交额前50"；`--prev-date` 语义变为锚点日期（向前取5个缓存日）。
- 本地验证（模拟11-05为"今日"）: 旧口径新进8只 → 新口径6只，正确过滤002008、300413两只徘徊票。
- 文档同步: AGENTS.md / DAILY_CONTENT.md / README.md / USAGE.md。

## 🚧 每日复盘升级（thesis逻辑跟踪+信息解读+情绪时序+研判验证+极端行情）— 进行中 (2026-10-30 开工)

设计文档: `REVIEW_UPGRADE_DESIGN.md`（S1~S7分步，每步本地验证→用户确认→下一步）。

### S1 thesis入config — ✅ 完成 (2026-10-30)
- THESIS_DRAFT.md（用户已确认版）8只持仓thesis三段式（逻辑/假设/失效）写入 `config/config.yaml` portfolio[].thesis
- 验证: yaml.safe_load合法、8票thesis三段式齐全、daily_report._get_portfolio()读取路径不受影响（只新增字段）
- THESIS_DRAFT.md 已按设计删除（内容已入config）

### S2 落盘层 — ✅ 完成 (2026-10-30)
- 新增 `analysis/review_history.py`: save_from_result(run结果→YYYYMMDD.json原子写入) / load / load_recent(n, before) / load_similar_days(F5相似日检索) / _calc_amount_vs_ma20(历史<5日返回None)
- `plans/daily_report.py` 接线: run()末尾try落盘(失败不影响报告); fetch_market_breadth新增max_lianban(涨停池lianban字段max, 供S3情绪周期定位)
- schema预留位: thesis_checks/info_digest(S4)、guidance.assertions(S5)、extreme(S6)先落空占位; 同日重跑保留已填充的非空字段
- 验证: mock数据落盘+读取容错(缺失/损坏JSON跳过)通过; 真实run(2026-10-29收盘数据)落盘成功——涨781/跌4727、涨停39/跌停41/最高4连板、两市成交15565亿、4指数快照、8票个股提示齐全
- `cache/` 已在.gitignore，落盘文件天然不入库; 首份历史文件 cache/review_history/20261029.json 保留作种子

### S3 情绪时序+周期定位(F3) — ✅ 完成 (2026-10-30)
- 新增 `analysis/sentiment_cycle.py`:
  - 热度打分(规则引擎, 可解释): 上涨家数0-30 + 涨停数0-25 + 最高连板0-20 + 成交额vs MA20偏离0-25 = 0-100分, 每分项带中文理由
  - 五档定位: H<30冰点 / 30-45修复 / 45-70发酵 / >=70高潮; 趋势T=今日H-前3日H均值, T<-8判退潮(历史<3日只按水平定位)
  - 硬覆盖: 上涨家数<800直接冰点(实测校准: 10-29大跌日涨停39/4连板仍拿中位分, 纯打分H=27~44不够冷, 普跌必须一票否决)
  - `build_timeseries_svg`: 纯字符串内嵌SVG三联图(上涨家数柱状红/涨跌停折线红绿/成交额蓝线+MA20黄虚线), 无外部库, 有多少天画多少天(冷启动首日1个点)
  - `attach_sentiment_cycle(result)`: 读落盘历史→写result[sentiment_cycle/sentiment_ts_svg/sentiment_ts_days], 任何异常只降级
- `plans/daily_report.py` 接线: run()中"7b情绪周期"先于"8落盘"执行; review_history.save_from_result 从 result.sentiment_cycle 取 phase 写入 sentiment.cycle_phase
- `templates/review_report.html`: 市场情绪板块内新增五档刻度条(当前档高亮着色)+依据句灰底卡片+SVG时序图(标题显示实际天数); 无数据时整块不渲染(现有元素全保留)
- 验证 `scripts/test_sentiment_cycle.py` 24项全过: 打分单调性/五档定档/退潮趋势/硬覆盖/缺失字段容错/SVG空+单点+20点/损坏历史文件跳过/模板三要素渲染; 落盘接线(cycle_phase写入+无cycle兼容None)单独验证; 浏览器vision质检SVG无重叠溢出
- 定档阈值校准记录: 初版(涨停45→10分/4连板12分/H档20/40/65)被10-29真实数据证伪——大跌日H=30越过冰点线, 校准为涨停45→8分/4连板11分/档位30/45/70

### S7 cron接线+全链路验证 — ✅ 完成 (2026-11-03)
- job 6c7b513b6407 提示词已更新: 强制后台运行(terminal background + process wait 900s, 时长预期8-12分钟)、保留NON_TRADING_DAY静默与MEDIA交付、最终回复附当日要点摘要(涨跌/情绪档位/极端触发/验证命中率)、子模块降级警告不阻塞交付
- 全链路sanity: 5个analysis新模块(review_history/sentiment_cycle/llm_interpret/verify_guidance/extreme_mode) import 全过
- **实跑验证通过**: 10-30(五)/11-02(一)/11-03(二) 连续3个交易日18:30 cron实跑——报告HTML正常生成(120-122KB)、JSON落盘完整(sentiment.cycle_phase/guidance.assertions/verification.rows/extreme字段齐全)、cron status=ok无delivery error。REVIEW_UPGRADE_DRAFT.md 已删除(内容已并入正式文档)。

### S6 极端行情(F5) — ✅ 完成 (2026-10-30)
- 新增 `analysis/extreme_mode.py`:
  - `check_triggers(result)`: 纯规则触发判断——上证/创业板≥±2%、上涨家数<1000或>4000、跌停>30或涨停>150、成交额较20日均值偏离>±30%(现算, 与落盘层同口径_calc_amount_vs_ma20); 数据缺失项跳过不误报
  - 归因: Google News RSS三组关键词(A股大跌/大涨、央行 政策、股市 今日, 走proxy, 同generate_ignition模式)→LLM 2-3句"今天为什么"(禁止编造, 新闻不足时只描述结构特征)
  - 结构拆解(纯规则): 涨跌停/涨跌家数/最高连板 + 权重vs题材分化(创业板-上证 gap≥1pct判定) + 领涨TOP5/领跌BOTTOM5(daily_report新增concepts_decline, 同一数据源零额外请求)
  - 历史对照: 情绪库相似日(load_similar_days≥2条时, 附其后1/5日上证表现) → 不足时上证日K兜底(近500根找±1pct相似涨跌幅日≤10例, 统计次1/5日平均+上涨概率; **只用close**, 红线: 严禁碰volume)
  - 持仓应对: LLM基于thesis+当日行情, overall+per_stock(过滤非持仓码+名称映射), 固定免责"仅供参考不构成投资决策"
  - 缓存 `cache/review_history/extreme_cache_YYYYMMDD.json`(why/hint两段, 输入hash); 各子项独立降级(失败=None), 整体失败不阻塞报告
- `plans/daily_report.py`: 7e步接线(7d研判验证后、8落盘前); concepts_decline领跌榜入result(降级路径空列表)
- `analysis/review_history.py`: extreme从result提取落盘(原固定占位改为data.get), 同日重跑保留已触发记录(原有逻辑)
- 模板: 🌪极端行情专区(暖橙警示配色)插在宏观环境后、市场情绪前; 触发才渲染; 徽章触发原因+🔍归因(附新闻)+🧩结构+📚历史对照表(library/kline双分支)+💼持仓应对+免责; extreme缺失(旧数据)兼容
- 验证: `scripts/test_extreme_mode.py` mock测试37项全过(触发边界±2.0%/1000家/跌停31/大涨3条/空数据/缓存命中0次LLM/LLM宕机降级/RSS宕机降级/library分支/落盘保留/模板5分支渲染); S3/S4/S5旧测试无回归
- **10-29真实大跌日回测**: 触发3条(创业板-4.45%/上涨781<1000/跌停41>30); RSS归因命中实因("美股纳指大跌超500点，半导体、存储股全线跳水"); 领跌F5G/CPO/光刻机与题材弱于权重(-3.63pct)一致; 情绪库仅1天不足→日K兜底10相似日(次5日平均-1.56%上涨概率0%); 8票应对提示质量好(瑞芯微"破位则减仓"、伊利"逆势收涨底仓拿住"); 浏览器vision质检通过(位置/配色红涨绿跌/表格无溢出)
- 测试产物已清理(/tmp/s6_*全删, 真实cache未污染)

### S5 研判验证(F4) — ✅ 完成 (2026-10-30)
- 新增 `analysis/verify_guidance.py`（共用 llm_interpret 的 _call_llm_json/qwen3.6-flash, 缓存 `cache/review_history/verify_cache_YYYYMMDD.json`）:
  - `generate_assertions(result)`: 当日规则引擎指引(market_view打分+advice)+市场数据 → LLM改写3-5条次日可验证断言 → result['assertions_today'] → 落盘 guidance.assertions（规则引擎本身不动, 符合DESIGN §五.10）
  - `verify_previous(result)`: 读前一交易日落盘的 assertions+stock_tips, 对照今日实际数据(指数/宽度/成交额/概念/个股涨跌) LLM逐条判 hit/miss/unclear(漏判兜底unclear, 越界序号忽略); 提示判定规则: 偏多→涨hit跌miss, 偏空→跌hit涨miss, 中性→±1%内hit/±1~3%unclear/超±3%miss; 命中率近5/20日滚动(扫历史verification字段+今日, unclear不计入分母)
- `plans/daily_report.py` 7d步接线(verify_previous→generate_assertions, 在7c LLM解读后、8落盘前); 失败降级verification=None/断言空, 不阻塞报告
- `analysis/review_history.py`: assertions/verification入record; 同日重跑不覆盖已有非空值
- 模板: 「✅ 昨日研判验证」板块插在指引之前(✓红✗绿？灰, A股配色; 断言区+持仓提示区+命中率栏); 指引板块末尾「📌 今日断言（明日验证）」蓝底盒; 无verification整块不渲染
- 验证: `scripts/test_verify_guidance.py` mock测试25项全过(断言缓存/无指引跳过/LLM宕机降级/验证缓存/漏判兜底/命中率滚动/落盘保留/模板渲染); 真实双日run: 10-29生成4断言, 10-30实跑验证12条(✓7 ✗3 ?2)命中率70%, 浏览器vision质检通过; S3/S4旧测试无回归
- 测试产物已清理(20261030.json盘前测试文件删除, 避免污染真实历史; 10-30收盘cron会重新落盘)

### S4 LLM解读流水线(F1+F2) — ✅ 完成 (2026-10-30)
- 新增 `analysis/llm_interpret.py`（两段式, 沿用llm_industry成熟模式: qwen3.6-flash/temp=0/config读key/scheme拼接防脱敏）:
  - 初筛: thesis+当日全部条目(公告/研报/新闻标题) → 每条 {level: major/neutral/noise, need_content}; LLM漏判条目按neutral兜底
  - 抓正文: 仅major且need_content, 每票≤4条——公告走东财PDF(art_code→pdf.dfcfw.com/H2_{art_code}_1.pdf+pymupdf, 三样本打印验证通过: 瑞芯微三季报12页/天赐董事会决议/生益业绩说明会), 新闻trafilatura(已装入hermes venv)失败降级正则抽<p>, 研报无正文源仅标题+机构+评级
  - 判定: thesis+条目(含正文摘录2500字/条)+近3日verdict历史 → {verdict: unchanged/strengthened/weakened/invalid_risk, reason≤40字, evidence≤3} + 每条major一句解读+影响标签; prompt明确要求同一信息不重复报警、连续weakened有新增证据才升级invalid_risk
  - 缓存 `cache/review_history/llm_cache_YYYYMMDD.json`(输入hash=thesis+条目标题集, 同日重跑0次LLM, 输入变化自动重调)
  - 降级: 单票LLM失败跳过该票(退回纯标题), 整体失败 result.llm_interpret_degraded=True 模板顶部灰条提示, 不阻塞报告
- `plans/daily_report.py` 接线: fetch_announcements 增加 art_code 字段; fetch_single_stock 新增 max_info 参数(持仓8条供初筛, 自选保持3条)且透传config thesis; run() 7c步(情绪周期后、落盘前)挂 attach_interpretations
- `analysis/review_history.py`: thesis_checks/info_digest 从 result 消费落盘(不再空占位)
- `templates/review_report.html`: ①顶部警示区(仅weakened/invalid_risk渲染, 红卡片+依据) ②卡片内🧠逻辑状态行(四色徽章+reason+evidence; 无thesis显示"未设置") ③信息条目分级(major加粗+灰字解读+利好红/利空绿/中性灰标签, noise淡化灰色, A股配色) ④底部📖持仓逻辑档案(details折叠, 有警示票自动open且排最前, thesis三段式pre+近5日判定历史)
- 验证: `scripts/test_llm_interpret.py` 28项全过(mock LLM两段式/缓存命中与失效/无thesis跳过/无条目unchanged/LLM失败降级/历史注入prompt/PDF抓取/模板五要素渲染+computed style核对); 真实端到端run(10-29收盘数据) 8票全过零降级——瑞芯微/柯力/先导strengthened、天赐weakened(Q3环比-13%命中thesis预警线, 判定与人工认知一致)、4票unchanged; 落盘JSON thesis_checks/info_digest各8条; 浏览器质检警示区/徽章/解读行/档案渲染正常
- 已知边界: run()不带date参数在盘前(0点后)会把当日数据标成今天——cron在18:30跑不受影响, 盘前手动补跑须显式传date

### S8 日K兜底升级: 单日涨跌幅相似 → 近5日形态相似 — ✅ 完成 (2026-11-03, 本地待commit)
- 起因: 用户指出单日涨跌幅相似无意义(丢位置/路径信息), 3-5日形态相似更有价值
- 新增 `analysis/similar_pattern.py` find_similar_pattern: 近5日收益率序列欧氏距离 + 60日位置分位差≤30过滤 + 相似日间隔≥3交易日去重叠 + top10; 只用close(红线)
- `analysis/extreme_mode.py` _history_from_kline 改为委托新模块: 窗口500→1000交易日, source改`kline_pattern`, matches新增dist/cum5/pos, 最近邻距离>4标weak=True; 情绪库主源不动
- `plans/daily_report.py` _fetch_index_kline 加None容错(实测新浪datalen=2000返回null会崩, 1000可用)
- 模板+`generate_review_cards.py` 卡片: kline_pattern分支新文案("近5日形态相似日·位置分位±30·近4年N例"), weak时红字提示"近4年无高相似形态日", 均兼容旧落盘source=kline
- 验证: `scripts/verify_similar_pattern.py` 全过(数据自检4项/单元9项/6个历史极端日新旧对照——新口径低位破位日匹配分位0-26低位日、高位回落日匹配分位64-90高位日, 形态与位置双维度区分正确); test_extreme_mode.py mock套件全过; 真实端到端(11-03)出10例
- 对照暴露旧口径三缺陷(已消除): 前视偏差(取"最近10条"不限目标日之前, 无法回测)、自我匹配(-7.34%极端日唯一命中是自己)、无区分度(2023-10-19与2024-11-14两个相反市况返回同一组日子)

---

## ✅ v3.23 点火雷达v6：LLM标签净化 + 绝对数量排序 — 已完成 (2026-10-13)

### 原因
v5渗透率打分让小板块价值凸显，但两个新问题：①大板块（500只×10%=50只）牛市外永远达不到满分线；②泛概念被擦边票撑大（实测AIGC桶19只触发股混有水处理/染料中间体票，最大子概念覆盖率仅53%，事件名失真）。同花顺成分表静态粘性无法修分母，改分子侧净化。用户方案：LLM按主营业务筛标签（只筛不造）+净化后按绝对数量排序。

### 实现
- 新增 `collectors/ths_stock_business.py`：F10主营业务采集（basic.10jqka company.html，industry_screener同链路），缓存 `data/stock_business_map.json` **TTL 180天**（用户要求：超期重新核对，防公司新增业务后按旧主营误剔新标签）
- 新增 `scripts/daily_content/llm_label_filter.py`：LLM净化（qwen3.6-flash temp=0 批20，prompt带正反例，只筛不造=输出强制∩候选），缓存 `data/llm_label_filter_cache.json`（标签集hash不变不重判），LLM失败降级全保留（宁松勿严）
- **ATTRIBUTE_CONCEPTS属性直通名单**（全量过375概念定稿）：政策地域/资质身份/指数持仓/地缘事件类标签不交LLM判（防误杀）、保留在个股标签但**不参与聚合排名**——验证教训：含属性时绝对数量榜被专精特新23只/一带一路14只霸屏，且属性桶与谁都重叠导致去重把军工误并入专精特新
- `generate_ignition.py`：L2'聚合前插净化、聚合/次级概念改用concepts_clean、排序改绝对触发家数（tiebreaker=板块量比>首放占比），v5加权score仍计算落盘供Phase2回测对比；LLM兜底事件合并排序同口径
- 当日全流程验证：净化抽查12只全对（华骐环保只留污水处理、安诺其只留染料），AIGC桶19→5只、人工智能桶33→3只；事件由v5的染料/NFT/手机游戏/黑龙江自贸区/AI视频变为军工(8只,珠海航展催化)/文化传媒(6只,量比1.37)/数字经济/高端装备/智慧城市——真主线浮出且催化对得上；6批LLM 1次超时重试成功、1只降级全保留
- 两个数据缓存文件已加.gitignore

### 核心改动
| 文件 | 改动 |
|------|------|
| `collectors/ths_stock_business.py` | 新增（主营采集+180天TTL缓存） |
| `scripts/daily_content/llm_label_filter.py` | 新增（标签净化+属性直通名单+持久缓存） |
| `scripts/daily_content/generate_ignition.py` | l2_concept_cluster插净化+绝对数量排序；_llm_fallback_cluster合并排序同口径；main打印口径 |
| `IGNITION_RADAR_DESIGN.md` | §12 v6设计+实施验证记录 |
| `AGENTS.md` / `PROGRESS.md` / `.gitignore` | 同步 |

## ✅ v3.22 资金矩阵引入板块量比（时序自比） — 已完成 (2026-10-12)

### 原因
用户指出：吸筹/主攻判定应考虑资金活跃度，但板块总成交额受成分股数量影响、股均成交额（能量）受板块天生活跃度偏置，截面比较都不严谨。方案：板块量比=今日成交额/自身近20日均额，时序自比免疫两个偏置。

### 实现
- 新采集器 `collectors/ths_board_hist.py`：直连 d.10jqka.com.cn 板块日K年文件（885码+hexin-v cookie），绕过 q.10jqka 详情页风控，375概念全量约2分钟零失败（仅新概念"2026一季报预增"无历史属正常）；缓存 cache/concept_amount_history.json 保留近70交易日成交额
- `generate_matrix.py`：merge_volume_ratio 合并量比 + 离群校验（K线今日额<gnzjl总额×0.4→NaN降级，实测抓到页岩气/固废处理当日K线未更新完）；ensure_history_fresh 幂等刷新接入 main
- firm 区：`能量≥med` → `板块量比≥1.2`（缺失降级旧口径）；lurk 区：新增 `成交≥30亿 + 量比1.1~3.0`（温和放量=悄悄建仓，爆量滞涨剔除）；徽章/说明/页脚同步
- 2026-10-12实跑对比：firm 剔除"证金持股"（量比不足靠能量入选的宽基桶漏网）；lurk 4→2个，剔除的拼多多概念/食品安全正是小板块单笔大单假信号

### 核心改动
| 文件 | 改动 |
|------|------|
| `collectors/ths_board_hist.py` | 新增（板块日K采集+缓存+load_board_volume_ratio/ensure_history_fresh） |
| `scripts/daily_content/generate_matrix.py` | merge_volume_ratio/vr_badge/select_zones(firm,lurk)/页脚/main幂等刷新 |
| `DAILY_CONTENT.md` / `AGENTS.md` / `README.md` / `PROGRESS.md` | 指标体系四层+数据源风控备忘+口径坑 |

### 后续（待用户确认）
点火雷达事件卡片加"所属板块量比"行：个股首放+板块温和放量=最优；个股放量+板块爆量=接力末端。→ 已确认并于同日实施，见下。

## ✅ v3.22b 点火雷达卡片接入板块量比标签 — 已完成 (2026-10-12)

### 实现
- 一级行业板块881日K接入 `collectors/ths_board_hist.py`（同一 d.10jqka 接口，90行业约20秒零失败）；映射表 `data/ths_industry_881_mapping.json` 由新脚本 `scripts/build_ths_industry_mapping.py` 生成（akshare直接返回881码，无需爬页）
- `generate_ignition.py`：match_board_vr（跳过名单>精确>别名表>"/、"拆分>归一化板块⊆事件名，严禁反向以宽配窄）+ ensure_industry_history_fresh 幂等刷新；board_vr 落盘 ignition_data_*.json（Phase 2 回测字段）
- `generate_ignition_html.py`：卡片头部三档标签——>2.0红「板块爆量·已是明牌」/ 1.1~2.0绿「温和放量·板块刚启动」/ <1.1灰「板块未放量·个股孤立异动」，附今额/20日均额；匹配不到诚实省略
- 实测教训（写入SKIP名单）：LLM行业标签"电力设备"误配881"电力"（发电公用事业）、"商贸/文旅"误配"贸易"——行业级混合宽词无单一板块对应，宁缺勿假
- 2026-10-12实跑：13个历史事件名 8匹配/5诚实省略，无误配

## ✅ v3.21 点火雷达催化层升级：双层检索+LLM汇集 — 已完成 (2026-10-07)

### 原因
用户指出：只搜行业名（LLM标签偏泛）时催化未必清晰准确，事件常由个股公告（中标/并购/业绩）带起，应加个股新闻并汇总排序。

### 实现
- L4 双层检索：事件名 + 主属前5只个股名（用户决策：前5足够，有催化前5就能体现），各取Google News RSS当日标题前5条
- LLM汇集（复用 qwen3.6-flash 链路）：过滤软文/名单稿/错配稿 → 去重合并 → 按重要性排序（个股直接催化>行业政策>泛观点）→ 输出≤3条 {source, text≤26字}；text不重复source名
- 降级：LLM两次失败回退原始标题罗列；全部原始标题存 ignition_data_*.json 的 catalysts 字段（Phase 2 回测催化质量用）
- 卡片催化区改版式：`· 来源｜摘要`，来源金色高亮，3条封顶不撑高卡片
- 09-30数据实跑验证：5事件全走LLM汇总；蓝丰生化收购/上海洗霸亿元大单等个股催化被正确选中排第一；导购软文、港股通名单稿、张冠李戴营销稿均被LLM过滤（"只有行业催化"=当天确无个股级公开催化，非搜索缺失）

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_ignition.py` | l4_catalyst 重写（_rss_titles提取 + _CAT_PROMPT + _llm_summarize_catalyst）；catalysts存JSON |
| `scripts/daily_content/generate_ignition_html.py` | 催化区渲染 source｜text 格式 |
| `IGNITION_RADAR_DESIGN.md` / `DAILY_CONTENT.md` | §6催化层 / 第4节L4 同步 |

## ✅ v3.20 点火雷达替代异常信号 — 已完成 (2026-10-07)

### 原因
用户反馈异常信号3张（放量滞涨/缩量新高/放量急拉）作用不大：缩量上涨很多是涨停（封板必然无量）、放量急拉很多也是涨停（废话信号）、放量滞涨混入了当天拉长柱的（形态相反）。根因：未排除涨停污染 + 单股孤立量价无板块语境。

### 方案演进（详见 IGNITION_RADAR_DESIGN.md）
- v1 反向概念索引（东财成分股）→ push2直连断连 + Playwright触发滑块，弃用
- v2 反向概念索引（同花顺q.10jqka成分股页）→ 约20次请求后403、IP封锁>25min，弃用
- v3 F10主营业务+关键词归类 → basic.10jqka可用但INDUSTRY_HIERARCHY缺半导体大类+单标签碎片化，弃用
- **v4（现行）LLM多标签归类**（用户提议：从业务反向归类、用LLM、多标签防相似分类被拆散）

### 核心实现
- 四层漏斗: L1触发（量比>2+涨幅≥3%+换手≥3%，剔ST/连板≥3，涨停保留标注）→ L2聚类（LLM多标签1~3个二级行业，固定TAXONOMY防漂移，三轮合并: R1主标签1.0/次标签0.5加权≥3、R3一级行业合并）→ L3标注（60日分位/首放判定/K柱形态）→ L4催化（Google News RSS，无新闻=暗流）
- P0概览页（用户提议）: 放量股总数四档涨幅分布 + 上涨段占比情绪标签（进攻/分歧/出逃）
- 结论标签: 🔥点火确认 / ⚠高位勿追 / 👁暗流观察 / 👁观察
- LLM: qwen3.6-flash（3.8-max批量超时60-90s）、批20只、temperature=0、持久缓存 data/llm_industry_cache.json（跨日一致，git不提交）

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_ignition.py` | 新增: 雷达主脚本（L1~L4 + 中间数据ignition_data_*.json保留供Phase2回测） |
| `scripts/daily_content/generate_ignition_html.py` | 新增: P0概览 + 事件卡片HTML（左右边距130px，红涨绿跌） |
| `scripts/daily_content/llm_industry.py` | 新增: TAXONOMY(20一级行业含半导体6细分) + classify_batch多标签归类 + 缓存 |
| `scripts/daily_content/generate_anomaly.py` | 触发信号3张下线，只保留连板梯队P4；不再抓全市场行情 |
| `scripts/daily_content/run_all.py` | 第4节改点火雷达（失败不阻塞连板梯队），文件清单动态化 |
| `IGNITION_RADAR_DESIGN.md` | 新增: 完整设计文档（方案演进/管线/决策记录） |
| `AGENTS.md` | 新增: 概念成分股数据源风控备忘（东财/同花顺q10jqka均不可全量爬，basic.10jqka F10正常） |
| `DAILY_CONTENT.md`/`USAGE.md`/`README.md`/`.gitignore` | 文档同步 + 数据缓存文件不提交 |

### 验证
09-30真实数据回跑: 放量股147只（82/35/14/16四档）→ 触发池46只 → LLM归类46只全成功 → 5事件（锂电池/材料7只、通用设备4只、基础化工R3合并4只、汽车零部件3只、新材料3只）+ 孤立25只。锂电池卡片: 龙蟠科技（涨停+底部p21+首放）排最前，结论自动判"⚠高位勿追"。6张图视觉质检通过。

### Phase 2（待做）
近60交易日回测"底部首放长阳"次日/5日胜率标注到卡片；LLM行业标签→同花顺885概念映射表（补主力净流入字段）；换手/量比阈值校准。

---

## ✅ v3.19 概念资金切主力口径 — 已完成 (2026-09-30)

### 原因
用户发现16点矩阵与18:30复盘的概念资金用的是全口径（主动买-主动卖，含散户），无法反映主力动向。实例：9/30推的粮食概念全口径+5.35亿，但同花顺APP主力-2.5亿（散户抢筹主力派发），全口径误导决策。

### 数据源攻坚（全部打印验证）
- ❌ 东财push2 f62主力字段: 首次探测成功后IP被限频封禁(TLS握手完成→HTTP层Empty reply)，cookie/UA/代理/多镜像均无效，放弃
- ❌ 同花顺data.10jqka gnzjl网页: 只有全口径字段，无主力拆分；zlzjl 404
- ❌ 新浪板块资金流: 板块级无分单字段；个股r0/r1聚合被用户否决(口径偏差大)
- ❌ 问财pywencai: 接口403(Nginx forbidden)
- ✅ **同花顺stockpage funds接口**: `stockpage.10jqka.com.cn/stock_page/api/v1/stockpage/funds/?code=<885码>&marketId=48`，返回超大/大/中/小四单流入流出净额。从 stockpage money-flow 页面网络抓包发现。无需hexin-v、无验证码。用户对照APP确认粮食概念主力-2.5亿一致
- 概念名→885码: 概念详情页 `q.10jqka.com.cn/gn/detail/code/<30xxxx>/` 隐藏域 `id="clid"`；375概念映射表零失败，构建约4分钟，全量资金抓取约70秒(0.1s间隔)

### 口径要点
- 主力净额 = 超大单+大单；四单净额之和恒为0（按委托单大小双侧记账），与全口径主动净额（主动买-主动卖）是两个正交切面，**不可相加**
- 背离信号: 主力流出≥0.5亿+主动流入≥2亿 = ⚠派发嫌疑；反向 = 吸筹嫌疑
- 主力缓存守卫: `cache/ths_mainforce_YYYYMMDD.json` 仅当日15:05后生成的有效（防盘前抓到旧交易日数据）

### 核心改动
| 文件 | 改动 |
|------|------|
| `collectors/ths_mainforce.py` | 新增: 主力资金采集(fetch_concept_main_force含缓存) + fetch_concept_flow_combined(主力/主动双口径+背离标记+宽基桶过滤) |
| `scripts/build_ths_885_mapping.py` | 新增: 概念名→885码映射表生成(输出data/ths_concept_885_mapping.json) |
| `scripts/daily_content/generate_matrix.py` | fetch_data净额/留存率改主力口径(留存率=主力净额/主力总额)；meta行加"主动±X亿"；派发/吸筹badge；页脚/象限文案改"主力"；ename 50→44px、emeta 28→22px防溢出；能量badge统一带"亿" |
| `scripts/daily_content/generate_concept_html.py` | fetch_full_concept_flow net改主力净额+active_net字段；p2改"主力净流入排行"带主动小注和背离badge |
| `plans/daily_report.py` | concepts_fund/concepts_change 改用fetch_concept_flow_combined(降级链: 主力→gnzjl全口径标注fallback)；format_report文本版双口径 |
| `templates/review_report.html` | 主力净流入TOP10四列(+主动净额列+badge+口径注释)；涨幅TOP10表头改"主力净额" |
| cron concept-mapping-check | 季度任务追加: 重建885映射表+主力接口验证 |
| `AGENTS.md`/`DESIGN.md`/`DAILY_CONTENT.md`/`USAGE.md`/`SKILL.md` | 数据源文档同步(双口径说明+背离规则+缓存守卫+历史教训) |

### 验证（9/29真实数据端到端）
- 矩阵5页溢出检测通过，vision质检meta无截断
- 复盘报告主力TOP10正确(华为概念主力+45.5/主动+75.5)；粮食概念diverge='distribution'✅
- 发现并修复模板bug: 涨幅榜表头"主动净额"实为主力净额数据(拼多多-0.27亿暴露)

---

## ✅ v3.18 抖音动画视频全部下线 — 已完成 (2026-09-27)

### 原因
用户评估：v3.12~v3.17 的11个动画视频内容粗糙（纯排版动画、信息价值低于图片版），决定退回纯图片流程。图片侧的增强（v3.14 IP角标/研判句/量比换手/信号标注、交易日检查、compute_quadrants/zone_content同源重构）全部保留。

另（同日）：TOP10/新进TOP50 的「盘后情报局 · Vol.N」角标去掉期号，只保留「盘后情报局」——期号纯顺序计数无信息价值，且计数器易被测试运行推高造成错乱。episode_counter.json 停用（文件保留），`get_episode_vol()` 保留备用。

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_{ruler,p0,zone,new_top50,anomaly}_video.py` | 删除（5个视频脚本） |
| `scripts/daily_content/run_all.py` | 移除步骤1b/2b/2c/3b/4b视频调用与产出清单视频插入逻辑；总结恢复"11张图" |
| `scripts/daily_content/generate_anomaly.py` | 移除v3.17加的anomaly_cache写入钩子（纯为视频服务，图片流程不依赖） |
| `scripts/daily_content/generate_stock_amount.py` / `generate_new_top50.py` | kicker去掉「· Vol.N」期号只留「盘后情报局」；停用get_episode_vol()调用（函数保留），episode_counter.json不再更新 |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 移除视频章节，恢复11图口径；DAILY_CONTENT.md顶部留下线备忘；IP角标描述同步去Vol |

### 保留不动
- `scripts/daily_content/prototype_ruler3_top10.py`（0ba2a3a带入的动画原型，暂留档，不在run_all流程内）
- `scripts/daily_content/ffmpeg_static`（未入库，AGENTS.md有引用）
- generate_matrix.py 的 `compute_quadrants()`/`zone_content()` 共享函数（图片同源使用）

### 若日后重做视频
弃用 Playwright 实时录屏（帧率/时序不可控），改用帧精确管线：HTML内暴露 `window.__render(t)` 同步渲染 → 逐帧截图(30fps) → 静态ffmpeg合成mp4。实践验证见 2026-09-27 期权策略科普视频任务。

---

## ✅ v3.17 异常信号捕捉四张动画视频 — 已完成 (2026-09-26)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_anomaly_video.py` | 新增：anomaly p1-p4四张动画视频(4个mp4，每条约7s)，复用同一录屏管线 |
| `scripts/daily_content/generate_anomaly.py` | 纯增量：出图后写 `anomaly_cache_YYYYMMDD.json`(signals+连板数据)，图片输出一字节不变 |
| `scripts/daily_content/run_all.py` | 步骤4b接入(失败不阻断)；产出清单每个mp4紧跟对应anomaly png；总结改"11张图+11个动画视频" |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 文档同步(11图+11视频，新增4b章节) |

### 动画结构（用户定稿，四张统一）
1. 「日期 + 异常信号捕捉」标题区**固定顶部全程展示**（不动画）
2. 栏目名（图标+名称，如「🚀 缩量新高」，**不含**括号说明）开场屏幕中央放大1.6倍停留1.6s → 飞向榜单卡片标题位置落位（落位瞬间fly层隐藏、真标题显现，Range测文字中心对齐）
3. 落位后轻微先后淡入(间隔300ms)：卡片+榜单行 → 页脚免责行；尾部定格3s
- 页脚「数据来源：沪深A股｜仅供参考」保留（用户确认，与四榜视频去页脚不同）
- IP角标/研判句暂不补（用户决定：还没有明确导向）
- 时间参数：TITLE_HOLD 1600 / TITLE_MOVE 900 / FADE_STEP 300 / FADE 600 / TAIL 3000 ms

### 数据链路
- 视频只读 `anomaly_cache_YYYYMMDD.json`（generate_anomaly.py 图片流程写入，同源零重抓，省约2分钟全市场抓取）
- 当日缓存缺失自动回退最近一份（节假日演示）；`--date` 可指定；`--html-only` 调试
- 9/26样片用9/24数据验证：接口重抓结果与9/24已发布图片HTML交叉比对 p1 4/4、p2 6/6、p3 10/10、连板5/5档全匹配

---

## ✅ v3.16 资金意图矩阵四榜动画视频 — 已完成 (2026-09-26)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_zone_video.py` | 新增：矩阵p1-p4四榜动画视频(4个mp4，每条约7s)，复用同一录屏管线 |
| `scripts/daily_content/generate_matrix.py` | 重构：四榜内容抽为共享函数 `zone_content(zkey,...)`（返回title/sub/verdict/section，图片p1-p4与视频同源）；页脚/kicker抽为 `ZONE_FOOTERS`/`ZONE_KICKERS` 常量。回归验证：重构后5张图片HTML与备份逐字节一致 |
| `scripts/daily_content/run_all.py` | 步骤2c接入(失败不阻断)；产出清单每个mp4紧跟对应matrix png；总结改"11张图+7个动画视频" |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 文档同步(11图+7视频，新增2c章节；四榜门槛规则按用户要求只存档文档、视频前端不展示) |

### 动画结构（用户定稿，四榜统一）
1. 开场：标题区只有「日期 + 榜名」（保留黑/绿/红/金配色），居中放大1.5倍展示1.6s → 落座顶部
2. 落座后其余内容轻微先后淡入（各间隔300ms）：副标题说明行 → 💡研判 → 榜单section（不逐行飞入）
3. 尾部定格3s
- 视频版去掉「盘后情报局」kicker角标+门槛规则页脚（用户确认：规则存档文档、前端不展示；图片版p1-p4保留）
- 视频版副标题自动剥离「X月X日收盘 ｜」日期前缀（标题区已有日期）
- 时间参数：TITLE_HOLD 1600 / TITLE_MOVE 900 / CONTENT_START 2800 / FADE_STEP 300 / FADE 600 / TAIL 3000 ms
- 内置程序化溢出检查；已知误报：`.emeta` 龙头名过长nowrap截7px为图片版同款行为
- 输出 `matrix_p{1..4}_video_YYYYMMDD.mp4`（交易日后缀同matrix图片）；`--html-only` 调试
- QA：9/25数据关键帧核对通过（标题放大帧居中完整、淡入层次帧、定格帧无盘后情报局字样）；当日p2/p3空榜、p4仅1条为真实数据
- cron prompt(16:00抖音日更)已同步：新增4个mp4产出说明

---

## ✅ v3.15 板块资金全景图动画视频 — 已完成 (2026-09-25)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_p0_video.py` | 新增：板块资金全景图动画视频(~14s mp4)，第三个视频化图表，复用龙虎标尺管线(Playwright录屏+ffmpeg_static) |
| `scripts/daily_content/generate_matrix.py` | 重构：四象限统计抽为共享函数 `compute_quadrants()`（图片p0与视频同源，数据逻辑单一来源，gen_p0改为调用它） |
| `scripts/daily_content/run_all.py` | 步骤2b接入视频生成(失败不阻断)；产出清单在matrix_p0后插入mp4；总结改"11张图+3个动画视频" |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 文档同步(11图+3视频，新增2b章节；象限判据等规则按用户要求只存档文档、前端不展示) |

### 动画结构（用户定稿，两轮反馈）
1. 标题区只有「日期 + 板块资金全景图」，居中放大1.5倍展示1.6s → 缩回顶部
2. 四张象限卡片依次飞入中央放大1.35倍（完整内容：图标+计数+标签+副注+之最）→ 落座2×2四宫格；顺序：健康上涨(左上)→涨但流出(右上)→跌却流入(左下)→跌且流出(右下)
3. 全部落座后，说明行(N个活跃板块…分四象限) + 研判句 一起淡入，位于标题与四宫格之间（用户第2轮反馈：研判放中间填补空白，不放底部；放大标题只留时间+标题）
- 前端去掉「盘后情报局」kicker/页脚（用户要求）；图片版p0不受影响
- 时间参数：TITLE_HOLD 1600 / TITLE_MOVE 900 / CARDS_START 2900 / STEP 1700 / FLY_HOLD 700 / SEAT 800 / VERDICT_GAP 600 / TAIL 3000 ms
- 布局：GRID_TOP=560, CARD_W≈481, CARD_H=430, STAGE_Y=1010, FLY_SCALE=1.35；说明+研判块top=290
- 输出 `p0_panorama_video_YYYYMMDD.mp4`（交易日后缀同matrix图片）；`--html-only` 调试
- cron prompt(16:00抖音日更)已同步：新增mp4产出说明，总时长提示改约4-5分钟

---

## ✅ v3.14 新进TOP50升级：图片增强 + 动画视频 — 已完成 (2026-09-25)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_new_top50.py` | 图片升级：IP角标(Vol.N复用episode_counter)+自动研判句；新增量比/换手两列(腾讯批量接口，字段打印验证)；信号标注(⚠巨量绿柱=量比>2且下跌/🟢资金进场=量比>1.2且上涨)；上下padding提至90px安全区；新增`--prev-date`测试参数 |
| `scripts/daily_content/generate_new_top50_video.py` | 新增：交易额新进TOP50动画视频(~21s mp4)，复用龙虎标尺管线(Playwright录屏+ffmpeg_static) |
| `scripts/daily_content/run_all.py` | 步骤3b接入视频生成(失败不阻断)；产出清单动态插入mp4；总结改"11张图+2个动画视频" |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 文档同步(11图+2视频，新增3b章节) |

### 动画结构（用户定稿）
1. 标题只有「日期+交易额新进TOP50」，先居中放大1.55倍展示；标题折两行(width 400px)，缩回顶部时width动画展开到800px恢复一行
2. 条目依次飞入中央放大，只显示名称/涨幅/成交额(+「新进榜·No.N」小字)，停留0.7s
3. 落位后显示完整7列(排名/名称+信号徽章/现价/涨幅/量比/换手/成交额)
4. 全部落位footer淡入，定格3s
- 行数自适应：行高=(1810-340)/n限幅[78,150]px，字号三档；空榜跳过(exit 0)
- 时间参数：TITLE_HOLD 1600 / TITLE_MOVE 900 / ROWS_START 2900 / STEP 1150 / FLY_HOLD 700 / SEAT 800 / TAIL 3000 ms

### 数据链路
- 图片与视频同源：视频脚本直接import图片脚本的 fetch_stock_amount / fetch_yesterday_top50_codes / fetch_tencent_extras / classify_signal，只读缓存
- 腾讯量比字段 parts[49]、换手 parts[38]（与anomaly已验证映射一致，本次再打印验证13/13只）
- 腾讯接口失败时降级显示"—"不阻断出图
- cron prompt(16:00抖音日更)已同步：新增mp4产出说明

---

## ✅ v3.13 review命令节假日静默 — 已完成 (2026-09-25)

### 核心改动
| 文件 | 改动 |
|------|------|
| `core/trading_calendar.py` | 新增：交易日检查共享模块（周末直接否；工作日对比新浪上证指数行情日期与今天；接口异常保守放行） |
| `core/cli.py` | `review` 命令入口接入交易日检查，非交易日打印 `NON_TRADING_DAY: <原因>` 并退出（exit 0），避免节假日用旧数据生成复盘 |

### 背景
- 中秋9/25实测：cron schedule `1-5` 只认星期不认节假日，休市日复盘日报/期权扫描照跑，用9/24过期行情生成报告
- 配套改动：5个cron prompt约定见 `NON_TRADING_DAY` 输出时回复 `[SILENT]` 完全静默（用户要求节假日不发任何消息）
- option-tracker 侧同款检查加在 `fetch_chain_sina.py` 入口（扫描/日报cron都先跑它，一处覆盖三个任务）
- 抖音日更 run_all.py 的交易日检查 v3.12 已做，本次逻辑与其一致并抽为共享模块

---

## ✅ v3.12 龙虎标尺动画视频 + 低质破局 — 已完成 (2026-09-25)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_ruler_video.py` | 新增：交易额TOP10龙虎标尺动画视频（~18s mp4，Playwright录屏+ffmpeg_static转码） |
| `scripts/daily_content/generate_stock_amount.py` | 新增：盘后情报局IP角标（Vol.期号，episode_counter.json每交易日+1）+ 今日一句研判（数据自动生成） |
| `scripts/daily_content/run_all.py` | 步骤1b接入视频生成；入口新增交易日检查（周末/节假日跳过） |
| `DAILY_CONTENT.md` / `README.md` / `USAGE.md` | 文档同步 |

### 背景（抖音低质整改第二阶段）
- 图片CSS迭代已到美学天花板（4套风格方向均被判"差强人意"），转向**图→视频**：抖音对视频的低质阈值宽于图文轮播，且动画每帧像素不同，彻底打破模板指纹重复
- TOP10 从纯表格升级为**排名标尺叙事**：中轴No.1~10等距，左右各5只交替飞入落座，兼具"逐支揭晓"的观看张力与排名结构的信息增量

### 视频形态（定稿 v3.2）
- 飞入：大卡片居中放大1.6倍，展示6项（名称/现价/涨幅/成交额/环比/箭头）
- 落座：缩至框内双行定格——第一行「名称+排名箭头」，第二行「成交额居左、环比居右」
- NEW股：金色徽章钉名称框左上角，行内不重复箭头
- 布局参数：PLOT_TOP=380 / PLOT_BOTTOM=1622 / ROW_H=260 / CARD_W=430，字号58/58/40/44px
- 超宽保护：JS逐档缩字号58→34px，边框不动
- 数据同源 generate_stock_amount.py（只读缓存不写），`--cache-date` 支持回测演示

### 环境修复
- 系统ffmpeg无libx264（仅rkmpp硬编，ARM上init失败）、Playwright自带ffmpeg仅vp8 → 用 imageio-ffmpeg 静态版（阿里云镜像），存为 `ffmpeg_static`（51MB，gitignore，重装方法见 DAILY_CONTENT.md）

### 交易日检查
- 节假日cron照跑会用旧数据出错日期内容（中秋9/25实测）→ run_all.py 入口对比上证指数行情日期（新浪hq.sinajs.cn第30字段）与今天，不一致则跳过（exit 0）；接口异常保守放行

---

## ✅ v3.11 概念板块资金意图矩阵转正 — 已完成 (2026-09-24)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_matrix.py` | 转正：prototype_matrix.py → generate_matrix.py，输出带交易日后缀 |
| `scripts/daily_content/run_all.py` | 概念板块环节替换为矩阵5图，总图数8→11，文件清单支持交易日后缀动态匹配 |
| `scripts/daily_content/verify_*.py` 等 | 入库四区验证脚本+溢出测试+布局测量 |
| `DAILY_CONTENT.md` / `README.md` | 文档同步 |

### 背景（抖音判低质整改）
- 旧版概念2图（涨幅榜+净流入榜）：数据源仅涨幅TOP50有采样偏差、绝对额不可跨板块比较、纯数据搬运无观点
- 新版矩阵5图：akshare同花顺全量373概念、留存率/能量归一化指标、四象限寻宝避坑、每页研判句+栏目角标破模板指纹

### 矩阵5图
- **p0 资金全景图**：活跃板块按 涨跌幅±0.3%×净额正负 四象限计数+一句资金面研判
- **p1 失血榜**：净额≤-3亿且成交≥50亿，按抽血率（净流出/成交额）排序，⚠背离标记
- **p2 对倒嫌疑榜**：涨幅>0.8%但留存率<1.5%且成交≥100亿（巨量不留钱）
- **p3 主攻方向榜**：涨幅≥0.5%+净额≥3亿+留存率≥3%+板块量比≥1.2（放量确认，v3.22起取代能量≥中位数）
- **p4 潜伏吸筹榜**：涨幅<0.5%+留存率≥4%+成交≥30亿+板块量比1.1~3.0（钱进价未动+温和放量，v3.22起）
- 空区诚实显示不凑数；`matrix_zone_cache_YYYYMMDD.json` 四区缓存支持次日NEW标记

---

## ✅ v3.10 抖音日更内容 — 已完成 (2026-09-18)

### 核心改动
| 文件 | 改动 |
|------|------|
| `scripts/daily_content/generate_stock_amount.py` | 新增：个股成交额TOP10（新浪全市场数据） |
| `scripts/daily_content/generate_concept_html.py` | 新增：概念板块资金流向（同花顺数据） |
| `scripts/daily_content/generate_anomaly.py` | 新增：异常信号捕捉 + 连板梯队（腾讯量比 + akshare涨停池） |
| `scripts/daily_content/run_all.py` | 新增：一键生成所有日更图片 |
| `DAILY_CONTENT.md` | 新增：抖音日更内容详细文档 |

### 新增功能
**抖音日更内容（3张竖屏图片 1080×1920）**

1. **个股成交额TOP10**
   - 数据源：新浪财经（全市场，按成交额降序）
   - 字段：排名、股票、代码、现价、涨幅、成交额
   - 布局：flex:1 均匀分布

2. **概念板块资金流向**
   - 数据源：同花顺概念板块
   - 展示：涨幅TOP10 + 净流入TOP10
   - 字段：概念名称、涨跌幅、净流入、领涨股

3. **异常信号捕捉**
   - 数据源：腾讯行情（量比）+ akshare（涨停池）
   - 信号：放量滞涨、缩量新高、放量急拉
   - 连板梯队：按连板数分组，超过5个显示"…等N家"

### 技术实现
- 新浪接口：`sort=amount, asc=0` 全市场按成交额排序
- 同花顺接口：字段[6]是净流入（流入-流出），不是流入资金
- flex布局：所有数据列用 `flex: 1` 平均分配空间
- 一键生成：`python scripts/daily_content/run_all.py`

### 已修复问题
1. 个股成交额数据源：从同花顺（50条限制）改为新浪（全市场）
2. 概念板块净流入：字段从 `flow_in` 改为 `net`
3. 布局不均匀：固定宽度改为 `flex: 1`

---

## ✅ v3.9 行业异动深度分析 — 已完成 (2026-09-14)

### 核心改动
| 文件 | 改动 |
|------|------|
| `templates/industry_screener.html` | 新增行业深度分析模块：核心催化、行业动态、行情回顾、有价值环节分析 |
| `plans/industry_screener.py` | 集成Google News搜索，自动为Top5行业生成分析报告 |

### 新增功能
**行业深度分析（Top5行业）**
- 🔥 **核心催化** — 3大驱动逻辑 + 海外市场规模
- 🌍 **行业动态** — 最新新闻（Google News），带日期和来源
- 📈 **近期行情回顾** — 时间线形式展示关键节点
- 🎯 **有价值环节分析** — 分梯队标的推荐（第一梯队/第二梯队/关注方向）

### 技术实现
- 使用Google News RSS搜索行业相关新闻
- 通过代理访问国际版搜索引擎（xray配置已添加bing/microsoft规则）
- Hermes gateway service添加HTTPS_PROXY环境变量（systemd override方式）
- 新闻去重和排序，优先展示最新、最相关的内容

---

## ✅ v3.8 基本面分析增强 — 已完成 (2026-09-10)

### 核心改动
| 文件 | 改动 |
|------|------|
| `collectors/finance.py` | 新增采集：存货周转天数、应收回款天数、研发费用+占比(新浪利润表)、多期历史数据(ROE/营收同比/净利同比) |
| `analysis/fundamental.py` | 新增维度：现金流质量(经营现金流/净利)、周转效率、多期趋势(同比增速)、研发占比(仅展示不参与评分)、基本面综合评分(100分制A-D评级) |
| `templates/stock_report.html` | 新增展示区：💧现金流质量、🔄周转效率、📈多期趋势(横向时期纵向指标表格+箭头)、🎯基本面综合评分(得分/满分) |

### 基本面评分体系 (100分)
| 维度 | 满分 | 说明 |
|------|------|------|
| 盈利能力(ROE) | 20 | ≥20→20, ≥15→16, ≥10→12, ≥5→6 |
| 毛利率 | 10 | ≥50%→10, ≥30%→7, ≥20%→4 |
| 财务安全(负债率) | 10 | <20%→10, <40%→7, <60%→4 |
| 成长能力 | 20 | 营收+净利同比增速综合 |
| 现金流质量 | 15 | 经营现金流/净利 >1.5→15, >1.0→12, >0.7→8 |
| 趋势方向 | 15 | ROE/营收/净利趋势(improving→5, stable→2) |
| 周转效率 | 10 | 存货+应收周转天数分档 |
| 分红记录 | 5 | 有分红→5 |

### 多期趋势表格说明
- **ROE、研发占比**：期间指标，环比(与上一财报期比较)
- **营收同比、净利同比**：累计值不能环比，使用同比增速(今年Q2 vs 去年Q2)
- 箭头(↑↓)表示**增速的变化方向**（加速/减速），不是绝对值涨跌
- 研发占比仅展示不参与评分

---

## ✅ v3.7.1 持仓股短线技术指标 — 已完成 (2026-09-08)

### 核心改动
| 文件 | 改动 |
|------|------|
| `plans/daily_report.py` | 新增短线指标计算：KDJ(9,3,3)、RSI(6日)、MACD(12/26/9)、均线排列、量价关系、连涨连跌、综合评分(-100~+100)、支撑/压力位 |
| `templates/review_report.html` | 持仓股详情新增「📐 短线操作提示」区域 |

### 反转信号检测
| 文件 | 改动 |
|------|------|
| `plans/daily_report.py` | 新增底部/顶部反转信号：超卖共振、KDJ低位金叉、MACD绿柱缩短、超买共振、KDJ高位死叉、MACD红柱缩短 |

---

## ✅ v3.7 个股深度分析（LLM 生成） — 已完成 (2026-07-20)

### 核心改动
| 文件 | 改动 |
|------|------|
| `analysis/business.py` | **新增模块**: LLM 生成 5 个深度分析板块（行业分析/产业链/竞争格局/业务构成/技术面解读），读取 Hermes config 获取 API 密钥 |
| `plans/stock_analysis.py` | 新增步骤12: 调用 business 模块，结果存入 result["business"] |
| `templates/stock_report.html` | 公司概况后新增 4 个 LLM 分析板块（行业/产业链/竞争/业务），技术面部分新增 LLM 解读区 |

### 数据源说明
- LLM 调用使用 Hermes 的阿里云 DashScope 接口（qwen3.7-max），自动从 `~/.hermes/config.yaml` 读取 api_key/base_url/model
- 输入数据来自已有 collector（company/fundamentals/technicals），不依赖东财
- 若 LLM 调用失败（无网络/无 key），模块静默返回空字符串，不影响报告生成

### 新增板块
| 板块 | 图标 | 内容 | 字数 |
|------|------|------|------|
| 行业分析 | 🏭 | 行业趋势、技术演进、政策环境、周期位置、增长点预测 | ~350 |
| 产业链分析 | 🔗 | 上游供应商、下游应用、产业链位置、供应链风险 | ~250 |
| 竞争格局 | ⚔️ | 主要对手、核心竞争力、市场份额、护城河 | ~230 |
| 业务构成 | 📦 | 产品线定位、收入结构、高增长业务、协同效应 | ~250 |
| 技术面解读 | 📖 | 用通俗语言解读技术指标含义，替代纯数字堆砌 | ~180 |

---

## ✅ v3.6 双轨评分体系 — 已完成 (2026-07-20)

### 核心改动
| 文件 | 改动 |
|------|------|
| `analysis/stock_picker.py` | 新增模块：双轨评分（轨道A板块强度+轨道B选股决策）+ 精选标的入场信号分类 + 跨概念共振检测 |
| `analysis/concept.py` | A1赚钱效应改为 `min(30, >7%占比×100 + 3~7%占比×50)`，新增up_ratio计算 |
| `collectors/em_concept.py` | Playwright请求字段加f21(流通市值)，成分股解析加flow_market_cap |
| `plans/concept_analysis.py` | 调用score_board_strength传stocks参数，排序改为资金流入倒序 |
| `templates/concept_report.html` | 去掉单轨评分，顶部排行按资金流入倒序展示（资金流入/涨幅/强度/选股），评分排行加列标题，底部增加双轨评分维度定义说明 |

### 双轨评分规则确认
**轨道A 板块强度 (100分)**:
- A1 赚钱效应(30): `min(30, >7%占比×100 + 3~7%占比×50)`
- A2 资金强度(25): 按流通市值≥500亿成分股数分档(≤5个→3分/亿, 5~15个→2分/亿, >15个→1分/亿)，上限15 + 放量股占比×15上限10
- A3 板块宽度(25): 上涨比例×25(上限20) + 涨停数×1(上限5)
- A4 持续性(20): 连涨3天+×3 + 连涨2天×2 + 刚启动×1，封顶20

**轨道B 选股决策 (100分)**: B1可买标的数(30) + B2标的质量(25) + B3追高风险(25) + B4新鲜度(20)，不变

**排序规则**: 按资金流入倒序，展示列：资金流入、板块涨幅、强度分、选股分

---

## ✅ v3.5 概念选股剔除北交所 — 已完成 (2026-07-18)

### 代码改动
| 文件 | 改动 |
|------|------|
| `plans/concept_analysis.py` | 构建`stock_details`时剔除北交所股票（代码首位4/8/9：43xxxx、83xxxx、87xxxx、920xxx） |

### 说明
北交所流动性差、交易规则不同（30%涨跌幅），不适合纳入选股候选池。仅在概念板块深度选股的成分股处理阶段过滤，不影响其他策略。

---

## ✅ v3.4 买方策略完善 — 已完成 (2026-07-18)

### 代码改动
| 文件 | 改动 |
|------|------|
| `collectors/options.py` | 新增`_calc_hv_std()`真正的HV60年化标准差（对数收益率std×√252），供胜率公式使用 |
| `plans/options_scan.py` | 新增`norm_cdf()`+`calc_win_probability()` BS d2胜率计算；收益率修复(每张口径)；买方增加win_prob≥10%过滤 |
| `templates/options_report.html` | 买方表格新增胜率列 |

### 新增指标
| 指标 | 公式 | 说明 |
|------|------|------|
| win_prob | BS d2: Φ(d2)认购 / Φ(-d2)认沽 | 到期达实值概率 |
| hv60_std | std(ln(C_i/C_{i-1})) × √252 | 真正的年化波动率标准差 |

### 验证结果
- ✅ 1110合约 → 417虚值通过 → 买方Top10含胜率
- ✅ 收益率单位修复：每张权利金/每张保证金
- ✅ BS胜率过滤：排除极低概率合约

---

## ✅ v3.2 期权卖方框架完善 — 已完成 (2026-07-17)

### 代码改动
| 改动 | 说明 |
|------|------|
| `collectors/options.py` | 标的列表从6只扩充到9只(补500ETF深/科创板50ETF/深证100ETF) |
| `plans/options_scan.py` | 收益率计算修复: 统一每张口径(premium×10000 vs 保证金) |
| `templates/options_report.html` | 按D/R/S框架重构报告模板 |

### 文档修复
| 文件 | 修改内容 |
|------|----------|
| DESIGN.md | 核心能力从5项精简为4项; options_scan描述改为D/R/S框架; 新增第8节ETF期权分析框架(标的/数据源/D/R/S公式/波动率全景/报告结构) |

### 验证结果
- ✅ 9只ETF全部采集成功, 共1110个合约
- ✅ 过滤后306个虚值期权参与排序
- ✅ 收益率计算验证: 权利金893元/张, 保证金4800元, 直接收益18.6% ✓
- ✅ HTML报告生成成功

---

## ✅ v3.3 期权买方策略实现 — 已完成 (2026-07-17)

### 核心逻辑
**买方机会 = 卖方不合适的合约**

卖方不愿意卖的合约特征：
- D值小（距离近，不安全）
- R值高（时间长，风险大）
- S值低（单位风险收益低）

买方角度看：
- 距离近 = 行权价接近现价，容易获利
- 时间长 = 等待波动的窗口充裕
- 成本低 = 权利金便宜（50~300元/张）

### 过滤条件
| 条件 | 公式 | 目的 |
|------|------|------|
| 虚值幅度 | \|现价-行权价\|/现价 > 3% | 排除近平值期权 |
| 直接收益率 | 权利金每张/保证金 < 20% | 不给卖方提供20%以上收益 |
| 天数范围 | 10~90天 | 时间窗口适中 |
| 权利金下限 | ≥ 0.005（每张≥50元） | 保证流动性 |
| 排序方式 | S值升序 | S值最低 = 卖方最不愿意卖 |

### 代码改动
| 文件 | 改动 |
|------|------|
| `plans/options_scan.py` | 新增买方过滤逻辑和排序，输出`buyer_top`字段 |
| `templates/options_report.html` | 新增第三部分买方Top10表格，展示虚值幅度/权利金/直接收益 |

### 验证结果
- ✅ 买方Top10权利金50~300元/张
- ✅ 直接收益均<20%（最高4.47%）
- ✅ 天数40~68天
- ✅ 虚值幅度均>3%
- ✅ 以深度虚值认购为主（500ETF、300ETF购）

### 文档更新
| 文件 | 修改内容 |
|------|----------|
| DESIGN.md | 新增8.4节买方策略框架（逻辑/过滤条件/设计意图），更新8.6报告结构（新增第三部分） |
| PROGRESS.md | 新增v3.3版本记录 |

## ✅ v3.1 文档与代码一致性修复 — 已完成 (2026-07-17)

### 代码修复
| 改动 | 说明 |
|------|------|
| `options_report.html` 模板 | 修复2处 `data.` 前缀遗漏 (seller_top\|length, buyer_top\|length) |

### 文档修复
| 文件 | 修改内容 |
|------|----------|
| DESIGN.md | 架构图: 补充daily_report.py/options_scan.py/breadth.py/options.py; CLI补充review/options命令; Plans表补充2个模块; 概念采集v6→v7; 关键经验重写; macro数据源改为akshare+新浪; Playwright用途限定 |
| README.md | Plans补充daily_report.py/options_scan.py; Collectors补充options.py/breadth.py; macro.py数据源; 期权Greeks描述修正; HTML主题说明; 数据源补充新浪期权 |
| USAGE.md | 复盘功能补充宏观环境/持仓详情; 数据源Playwright→HTTP API; 期权Greeks→Delta+IV/HV; 期权数据源修正; HTML主题说明 |

## ✅ v3.0 三项目合并 — 已完成 (2026-07-16)

将 `stock_review`、`stock-analysis-pro`、`etf-options-analyzer` 合并为统一仓库。

### 合并内容
| 模块 | 来源 | 状态 |
|------|------|------|
| `collectors/breadth.py` | stock_review | ✅ 涨跌家数+涨跌停 |
| `collectors/options.py` | etf-options | ✅ 期权数据采集 |
| `collectors/etf_kline.py` | etf-options | ✅ ETF K线 |
| `collectors/greeks.py` | etf-options | ✅ Greeks数据 |
| `plans/daily_report.py` | stock_review | ✅ 每日复盘编排 |
| `plans/options_scan.py` | etf-options | ✅ 期权全合约扫描 |
| `analysis/hv.py` | etf-options | ✅ 历史波动率(HV60) |
| `analysis/seller.py` | etf-options | ✅ 卖方机会排名 |
| `analysis/buyer.py` | etf-options | ✅ 买方机会排名 |
| `analysis/smile.py` | etf-options | ✅ 微笑曲线 |
| `templates/review_report.html` | stock_review | ✅ Jinja2复盘模板 |
| `templates/options_report.html` | etf-options | ✅ 期权报告模板 |
| `data/portfolio.json` | stock_review | ⚠️ 已移除 — 持仓统一在 config.yaml |
| CLI: review/options/portfolio | 新增 | ✅ 统一入口 |
| config.yaml 持仓管理 | stock_review | ✅ 合并配置 |
| Cron Job 更新 | 6c7b513b6407 | ✅ 指向新路径 |

### CLI 新增命令
```bash
python3 core/cli.py review [--html]    # 每日复盘
python3 core/cli.py options [--top 10]  # 期权扫描
python3 core/cli.py portfolio [--action list/add/rm/update]  # 持仓管理
```

### 验证结果
- ✅ 语法检查: 全部 .py 通过 py_compile
- ✅ 导入链: collectors.breadth, plans.daily_report, plans.options_scan 均可导入
- ✅ CLI dry-run: portfolio list 正常输出
- ✅ Jinja2 模板: review_report.html 渲染成功 (9517 bytes)
- ✅ 凭证脱敏: 无硬编码 Cookie/UT
- ✅ Cron Job: 已更新指向新路径


# stock-analysis-pro 项目进度

**最后更新**: 2026-07-14

---

## ✅ Req1 个股分析 — 已完成 (2026-06-13 凌晨)

完整度：7/9 核心维度已跑通，用户已验证通过（瑞芯微 603893 测试）

### 已实现
| 维度 | 状态 | 关键内容 |
|------|------|---------|
| 公司概况 | ✅ | 实控人/上市日期/注册资本/主营业务/产品类型/下游应用 |
| 综合评分 | ✅ | 四维打分(技术/基本/资金/舆情) + 信号/警告 |
| 估值 | ✅ | PE/PB/总市值/流通市值/换手率 |
| 技术面 | ✅ | MA5/10/20/60/120/250, MACD, KDJ, RSI, BOLL, 量比, 换手率分级, 60d/250d分位, 支撑压力 |
| 基本面 | ✅ | ROE/毛利率/负债率/营收增速/净利增速, 一致预期, 每股数据, 分红历史 |
| 资金面 | ✅ | 成交额/近N日高低中位/量比, 北向持股(有则显示) |
| 舆情 | ✅ | 股吧热帖/情绪评分/东财新闻/分析师评级/互动易问答 |

### 遗留项
| 维度 | 状态 | 原因 |
|------|------|------|
| 估值分位+同业对比 | ⏸️ P1 | 需补充接口 |
| 主力资金流 | ❌ 阻塞 | 东财push2封锁中 |
| 融资融券 | ❌ 阻塞 | 接口不稳定 |
| 行业对比/风险排查/事件催化/筹码分布/机构持仓 | ⏸️ 待开发 | 下一批次 |

---

## ✅ Req2 概念板块分析 — 已完成 (2026-06-13 晚，06-14 修复2个BUG)

### 需求逻辑（用户确认）
1. **全景扫描** → 全市场概念 Top10，过滤宽泛概念（两融/昨日/次新等）
2. **趋势定性** → 判断刚启动 vs 主升浪 vs 尾声，锁定刚开始动的和最强的
3. **归因分析** → 概念相关新闻搜集 + 简要总结 + 资金分析（如有）
4. **机会挖掘** → 成分股统计 + 领涨龙头 + 技术突破 + 资金共振

### 已实现
| 模块 | 状态 | 说明 |
|------|------|------|
| 概念排行 | ✅ | 新浪备选源，按成交额排序 Top10，智能过滤+龙头去重 |
| 趋势定性 | ✅ | 龙头股60日K线代理(MA金叉/多头排列/涨幅定性) |
| 成分股统计 | ✅ | 涨跌分布(全量100只) + 领涨Top5(涨跌幅/换手/成交额) |
| 新闻归因 | ✅ | 东财搜索API，按概念名关键词搜索，带日期/媒体/摘要 |

### 06-14 修复的BUG
| BUG | 原因 | 修复 |
|-----|------|------|
| leader_pct 读到的是龙头股价而非涨跌幅 | `parts[10]`(股价) 应为 `parts[9]`(涨跌幅) | 修正索引，数据验证通过 |
| 成分股只取80只导致涨跌分布失真 | `num=80` 遗漏20只股票 | 改为 `num=100` |

### 数据源
| 数据 | 来源 | 备注 |
|------|------|------|
| 概念排行 | 新浪 newFLJK | 稳定可用 |
| 概念成分股 | 新浪 getHQNodeData | 稳定可用 |
| 龙头K线 | 新浪 getKLineData | 60日K线代理概念趋势 |
| 新闻归因 | 东财搜索API | search-api-web.eastmoney.com，JSONP格式 |

### 运行方式
```bash
# CLI
python3 core/cli.py concept

# 直接运行
python3 plans/concept_analysis.py --count 10

# JSON输出
python3 core/cli.py concept --json
```

### 代码结构
```
/home/cat/stock-analysis-pro/
├── core/cli.py              # CLI入口，stock/concept子命令
├── collectors/              # 数据采集层
│   ├── quote.py             # 行情(东财+新浪兜底)
│   ├── finance.py           # 财务数据
│   ├── flow.py              # 资金流
│   ├── info.py              # 公司信息
│   ├── sentiment.py         # 舆情
│   ├── concept.py           # 概念排行+成分股+龙头K线+新闻
│   └── cache.py             # 缓存
├── analysis/                # 分析层
│   ├── technical.py         # 技术面(完整)
│   ├── fundamental.py       # 基本面
│   ├── valuation.py         # 估值
│   ├── capital.py           # 资金面
│   ├── sentiment.py         # 舆情
│   ├── scorer.py            # 评分
│   ├── company.py           # 公司概况
│   └── concept.py           # 概念趋势定性+机会挖掘
├── plans/
│   ├── stock_analysis.py    # Req1 个股分析入口
│   └── concept_analysis.py  # Req2 概念分析入口(完整)
└── micro_old/ fetchers_old/ macro_old/  # 旧版参考
```

---

## 关键经验
1. **东财push2/push2his对服务器IP全面TCP封锁**，包括代理IP
2. **新浪可用作行情+概念备选**，概念排行/成分股/个股K线均可用
3. **概念K线无直接接口**，用龙头股60日K线代理趋势定性
4. **akshare的stock_board_concept_*系列** 在服务器上也被封锁(RemoteDisconnected)
5. **涨跌停数据用akshare**(stock_zt_pool_em)，不依赖东财push2
6. **每次个股分析必须输出完整报告**，不得遗漏维度
7. **先确认需求再写代码**，不要上来就实现
8. **东财搜索API(search-api-web)可用**，JSONP格式需去掉jQuery()包装，支持概念关键词搜索新闻

---

## 📝 文档完善 — 2026-06-14

### DESIGN.md (v1.0)
- 完整重写，反映新三层架构 (collectors → analysis → plans)
- 包含: 模块清单(行数/数据源/状态), 数据源路由策略, 评分体系, 概念趋势定性逻辑
- **旧代码迁移对照表**: 逐模块标注迁移状态(✅/⚠️/🔴/🟡)
- **待完成清单**: P0(宏观层迁移) / P1(功能补全) / P2(工程质量)

### SKILL.md (v1.0.0)
- 完整重写为 Hermes Agent skill 文档
- 包含: 全部CLI命令示例, 三层架构说明, 6大分析维度, 数据源一览表, 服务器环境
- **常见陷阱**: akshare代理, JSONP解析, 新浪字段映射, 概念K线代理, push2封禁
- 评级阈值已修正为代码实际值 (60/30/10)

---

## ✅ P0 宏观层 — 已完成 (2026-06-14)

### 新增模块
| 模块 | 行数 | 功能 |
|------|------|------|
| `collectors/macro.py` | ~270 | global_macro(美债/利率/金银油) + domestic_macro(CPI/PMI/M2/LPR) + zt_pool(涨停复盘) |
| `analysis/macro.py` | ~230 | analyze_global(环境定性) + analyze_domestic(经济周期/流动性) + analyze_event(市场情绪) + synthesize(综合研判) |
| `plans/global_macro.py` | ~150 | 编排: 国际→国内→事件→综合, 含 format_report 文本输出 |

### 数据验证 (2026-06-14 实测)
- 美债10Y: 4.48% ✅ | 美联储利率: 4.5% ✅ | 黄金/白银/原油: 实时价格 ✅
- CPI: 0.4% ✅ | PMI: 49.4 ✅ | M2: 8.8% ✅ | LPR: 1Y=3.0%, 5Y=3.5% ✅
- 涨停89只 ✅ | 最高4连板 ✅ | 热门方向: 工业金属(11只) ✅
- 综合研判: 偏多(+2分) ✅

### 旧代码处置
- `macro_old/fetchers/global_macro.py` → 已迁移到 `collectors/macro.py`, 增加了 `_safe_latest` 列名自适应和 change_pct 计算
- `macro_old/fetchers/domestic_macro.py` → 已迁移到 `collectors/macro.py`, 同样使用自适应列名
- `macro_old/fetchers/event.py` → 已迁移到 `collectors/macro.py`, 增加了连板分布统计
- `macro_old/fetchers/sector.py` → 旧版本就是TODO stub, 暂未迁移(行业板块数据源待确认)
- `macro_old/analyzers/*` → 旧版本全部TODO stub, 全新设计了 `analysis/macro.py`

---

## 📋 剩余待完成清单

### ✅ P1 — 功能补全 (已完成 2026-06-14)
| # | 任务 | 状态 |
|---|------|------|
| 1 | 舆情补全: 集成东财新闻搜索 | ✅ 已完成 |
| 2 | 新浪新闻搜索评估 | ✅ 已测试，无补充价值，放弃 |
| 3 | 主力资金流替代方案 | ⏸️ 无可用数据源，暂不实现 |
| 4 | 概念资金流替代方案 | ⏸️ 无可用数据源，暂不实现 |
| 5 | 融资融券数据源 | ⏸️ 无可用数据源，暂不实现 |
| 6 | 行业板块数据 | ⏸️ 无可用数据源，暂不实现 |
| 7 | **互动易/上证e互动**（⚠️ 重要） | ⏸️ 投资者问答是舆情核心，巨潮/上证e互动/akshare 均不可用(SPA无JSON)。待找到数据源后优先实现 |

**说明**: 3-7项因服务器IP限制或接口不可用，暂无数据源。文档保留标记为"未完成"，不删除相关设计。

### ✅ P2 — 工程质量 (已完成 2026-06-14)
| # | 任务 | 状态 |
|---|------|------|
| 1 | config/default.yaml 修正 | ✅ 权重改为4维度(各0.25) |
| 2 | __pycache__ 清理 | ✅ git中无缓存文件 |
| 3 | 旧代码清理 | ✅ 删除 micro_old/macro_old/fetchers_old/analyzers_old (1592行) |
| 4 | 单元测试 | ⏸️ 暂不实施 |

---

### ✅ P3 — 优化与分析增强 (已完成 2026-06-14)

| # | 任务 | 状态 | 说明 |
|---|------|------|------|
| 1 | 北向时间窗口修复 | ✅ | 换用 `stock_hsgt_individual_em`，加过期标注(港交所2024-08停止披露) |
| 2 | 权重配置一致性 | ✅ | `scorer.py` 读取 `config/default.yaml`，支持动态权重缩放 |
| 3 | 量价关系分析 | ✅ | 放量突破(+4)/缩量回调(+2)/天量天价(-5) 三种信号 |
| 4 | 多头/空头排列判断 | ✅ | MA5>10>20>60 多头(+5), MA5<10<20<60 空头(-5) |
| 5 | 多维共振评分 | ✅ | 3维同向+8分, 4维同向+12分 |
| 6 | 概念分析缓存 | ✅ | 10分钟TTL文件缓存(`cache/`) |
| 7 | JSON summary模式 | ✅ | `--summary` 输出~200 token紧凑JSON |
| 8 | 估值水平评估 | ✅ | PE/PB绝对值区间评分(行业均值API被封) |
| 9 | 大盘指数环境 | ✅ | 上证/深证/创业板实时 + 个股相对强度 |
| 10 | 大宗交易数据 | ⏸️ | 新浪接口返回空数组，暂无可用数据源 |
| 11 | 股东变动数据 | ✅ | 同花顺大股东增减持(akshare) |
|| 12 | 历史对比 | ✅ | 快照缓存+价格/评分/评级变化对比 |

---

## 📋 2026-06-15 更新

### HTML 报告系统 (新增)
| # | 任务 | 状态 |
|---|------|------|
| 1 | `templates/base.html` 暗色主题 + CSS 变量 + 移动端适配 | ✅ |
| 2 | 6 个可复用组件 (metric_grid / signal_badge / score_gauge / progress_bar / data_table / collapsible) | ✅ |
| 3 | `stock_report.html` 个股分析报告模板 (8 模块) | ✅ |
| 4 | `concept_report.html` / `market_report.html` 占位模板 | ✅ |
| 5 | `core/html_renderer.py` 通用 Jinja2 渲染器 | ✅ |
| 6 | CLI `--html` 参数 (analyze / concept / market) | ✅ |

### 互动易问答数据源 (新增)
| # | 任务 | 状态 |
|---|------|------|
| 1 | `collectors/sentiment.py:interactive_qa()` — 东财互动易采集器 | ✅ |
| 2 | `analysis/sentiment.py` 集成互动易数据 | ✅ |
| 3 | HTML 模板新增互动易折叠面板 | ✅ |
| 4 | 数据源: `guba.eastmoney.com/qa/qa_search.aspx` (Direct, 无需代理) | ✅ |

### Bug 修复
| Bug | 修复 |
|-----|------|
| `change_pct` 读到涨跌额而非涨跌幅 | 腾讯 API `d[31]` → `d[32]` |

---

## 📋 2026-06-17 更新

### 概念"刚启动"判定优化

**问题**: 旧逻辑仅用"首日上涨 (consecutive_days==1)"判定刚启动，但之前可能已经涨过一波，不算真正底部启动。

**改进**: 新增近一月低点对比过滤

| # | 改动 | 说明 |
|---|------|------|
| 1 | `_get_limit_up_pct(symbol)` | 按代码前缀区分涨停幅度：主板10%、创业板/科创板20%、北交所30% |
| 2 | `_is_just_started(klines, symbol)` | 双重条件：①首日上涨 ②当前价相对近20日低点涨幅 ≤ 涨停×1.2 |
| 3 | 动量分类重构 | `just_started` 从 `days==1 and pct>0` 改为调用 `_is_just_started()` |
| 4 | breakout_stocks 筛选 | 改用 `rise_from_low < threshold` 替代 `consecutive_days<=1` |
| 5 | 输出增强 | 突破股显示"距月低+X%"，直观展示启动位置 |

**阈值设计**:
- 主板: 涨停10% × 1.2 = **12%** (首次涨停不被排除)
- 创业板/科创板: 涨停20% × 1.2 = **24%**
- 北交所: 涨停30% × 1.2 = **36%**

**修改文件**: `analysis/concept.py`, `plans/concept_analysis.py`

### 概念数据源重构 — 东财push2直连 (v4)

**问题**: 
- 新浪概念列表过时 (175个，无芯片/半导体/AI等热门概念)
- 手动维护热门概念成分股不准确 (如存储芯片票被错误归入HBM)
- 与stock_review项目耦合，Cookie管理混乱

**方案**: 东财push2直连 + 离线增量缓存 + 独立Cookie管理

| # | 改动 | 说明 |
|---|------|------|
| 1 | `collectors/em_concept.py` | 东财push2采集器 (独立Cookie, 离线缓存, 增量合并) |
| 2 | `analysis/concept_rank.py` | 重写: 资金流入排序, top_n个概念, 离线兜底 |
| 3 | `plans/concept_analysis.py` | 适配新接口, 删除load_concept_mapping调用 |
| 4 | `data/em_cookie.txt` | 独立Cookie存储 (不再读取stock_review) |
| 5 | `data/concept_cache.json` | 离线概念缓存 (增量更新, 逐次积累) |
| 6 | 删除 `data/concept_mapping.json` | 新浪映射表已废弃 |
| 7 | 删除 `data/hot_concepts_manual.json` | 手动维护概念已废弃 |

**核心逻辑**:
1. **排序**: 按资金流入(f62)排序概念, 过滤非行业概念, 保留top_n个
2. **成分股**: 按成交额(f6)获取前100只, 合并到离线缓存 (增量: 新增股票追加)
3. **兜底**: 在线失败时从离线缓存读取 (离线缓存会越来越完整)
4. **Cookie**: 独立存储, 过期时向用户索要, 不与stock_review混用

**数据验证** (2026-06-18):
- 概念列表: 10个有效概念 (资金流入排序, 过滤非行业) ✅
- 半导体概念(BK0917): 100只成分股, 均涨+9.12%, 资金流+170亿 ✅
- 离线缓存: 10个概念, 916只成分股 (首次运行即建立) ✅

**修改文件**: 新增 `collectors/em_concept.py`, `data/em_cookie.txt`, `data/concept_cache.json`; 重写 `analysis/concept_rank.py`; 修改 `plans/concept_analysis.py`

---

## 📝 2026-06-18 配置管理重构

### Cookie配置统一管理

**问题**: 
- Cookie分散在多个位置 (`data/em_cookie.txt`, 硬编码等)
- 没有配置模板，用户不知道需要哪些配置
- 本地开发时需要手动复制文件

**方案**: 统一配置文件管理

| # | 改动 | 说明 |
|---|------|------|
| 1 | `config/config.example.yaml` | 配置模板，提交git，用户参考 |
| 2 | `config/config.yaml` | 实际配置，不提交git，本地使用 |
| 3 | `collectors/em_concept.py` | 从 `config.yaml` 读取Cookie |
| 4 | `.gitignore` | 添加 `config/config.yaml` |
| 5 | 删除 `data/em_cookie.txt` | 已废弃 |

**配置项**:
```yaml
eastmoney:
  cookie: "your_cookie_here"  # 浏览器F12获取
  ut: "8dec03ba335b81bf4ebdf7b29ec27d15"  # 固定参数
```

**使用流程**:
```bash
# 1. 复制模板
cp config/config.example.yaml config/config.yaml

# 2. 填入实际Cookie
vim config/config.yaml

# 3. 运行程序
python3 plans/concept_analysis.py
```

**本地开发**: 直接从 `config.yaml` 读取，无需额外操作

**用户部署**: 
1. 复制 `config.example.yaml` 为 `config.yaml`
2. 填入自己的东方财富Cookie
3. 运行程序

**Cookie有效期**: 通常1-7天，过期时需要重新获取

**修改文件**: 新增 `config/config.example.yaml`, `config/config.yaml`; 修改 `collectors/em_concept.py`, `.gitignore`; 删除 `data/em_cookie.txt`

---

## 📋 2026-06-20 Bug修复

### 持续性分布口径矛盾修复

| Bug | 原因 | 修复 |
|-----|------|------|
| 持续性分布"下跌"包含平盘/微涨 | 用`consecutive_down_days`判断，但实际跌幅可能≥0 | 改为真实跌幅<0判定"下跌"，新增"震荡/平盘"类别 |
| `breakout_stocks`过滤与`just_started`计数不一致 | breakout用`consecutive_days<=1`，just_started用双重条件 | 统一加`consecutive_days<=1`条件，与just_started口径一致 |

**修改文件**: `analysis/concept.py`, `plans/concept_analysis.py`

---

## 📋 2026-06-21 概念采集重构 v5→v6 (Playwright)

### 核心改动: 东财push2直连 → Playwright页面导航拦截

**问题**: 东财push2直连在服务器IP上频繁限流(ERR_EMPTY_RESPONSE)，Cookie无法根治。

**方案**: 用Playwright真实浏览器访问东财行情页，拦截XHR响应获取数据。

| # | Commit | 改动 |
|---|--------|------|
| 1 | `5e5b736` | 概念选股只对过滤后的top10拉成分股，其余60个用API涨跌家数填充 |
| 2 | `eb5b9e6` | 合并为单次Playwright会话，去掉auto模式 |
| 3 | `ee053aa` | 成分股获取改为页面导航拦截，避免反爬 |
| 4 | `6b039e3` | 兼容东财新版dataapi域名，更新拦截规则 |
| 5 | `d5dd5bc` | 成分股获取改为详情页滚动触发懒加载 |
| 6 | `2c5f531` | 开放为Hermes Skill，支持其他用户部署使用 |

**新增模块**:
| 模块 | 行数 | 功能 |
|------|------|------|
| `collectors/em_browser.py` | 376 | 共享Playwright浏览器会话 (F10/股吧/搜索/研报) |
| `collectors/em_concept.py` | 770 | 概念采集v6 — Playwright页面导航拦截 (替代push2直连) |
| `config/__init__.py` | 59 | 统一配置管理 (Cookie + 代理 + get_proxy()) |

**修改模块**:
| 模块 | 改动 |
|------|------|
| `analysis/concept.py` | 418行，适配新数据源接口 |
| `analysis/concept_rank.py` | 259行，概念排名引擎重写 |
| `plans/concept_analysis.py` | 332行，适配Playwright采集器 |
| `collectors/sentiment.py` | 280行，新增互动易+新闻搜索+分析师评级 |

---

## 📋 当前代码结构 (2026-06-21)

```
/home/cat/stock-analysis-pro/
├── core/
│   ├── cli.py              # 489行 CLI入口 (analyze/concept/market/add/rm/list)
│   └── html_renderer.py    # 81行  Jinja2通用渲染器
├── collectors/
│   ├── quote.py            # 190行 行情(腾讯+新浪)
│   ├── finance.py          # 105行 财务数据(akshare)
│   ├── flow.py             # 156行 资金流(腾讯+akshare)
│   ├── info.py             # 56行  公司信息(东财F10+同花顺)
│   ├── sentiment.py        # 280行 舆情(股吧+互动易+新闻+分析师评级)
│   ├── em_concept.py       # 797行 概念采集v7(HTTP API+Cookie主链路, Playwright辅助F10)
│   ├── em_browser.py       # 376行 共享Playwright会话(F10/股吧/搜索/研报)
│   ├── concept.py          # 215行 旧版概念采集(新浪,已废弃)
│   ├── macro.py            # 354行 宏观数据(全球+国内+涨停复盘)
│   ├── cache.py            # 40行  TTL缓存
│   └── __init__.py
├── analysis/
│   ├── technical.py        # 265行 技术面
│   ├── fundamental.py      # 74行  基本面
│   ├── valuation.py        # 44行  估值
│   ├── capital.py          # 17行  资金面
│   ├── sentiment.py        # 80行  舆情
│   ├── company.py          # 82行  公司概况
│   ├── scorer.py           # 404行 综合评分(4维±25)
│   ├── concept.py          # 418行 概念趋势定性+机会挖掘
│   ├── concept_rank.py     # 259行 概念排名引擎
│   └── macro.py            # 351行 宏观分析
├── plans/
│   ├── stock_analysis.py   # 152行 个股分析编排
│   ├── concept_analysis.py # 332行 概念分析编排
│   └── global_macro.py     # 191行 宏观概览编排
├── templates/
│   ├── base.html           # 197行 暗色主题+CSS变量+移动端
│   ├── stock_report.html   # 440行 个股报告模板(8模块)
│   ├── concept_report.html # 245行 概念报告模板
│   ├── market_report.html  # 244行 市场报告模板
│   └── components/         # 6个可复用组件
│       ├── metric_grid.html
│       ├── signal_badge.html
│       ├── score_gauge.html
│       ├── progress_bar.html
│       ├── data_table.html
│       └── collapsible.html
├── config/
│   ├── __init__.py         # 59行  配置管理(Cookie+代理+get_proxy)
│   ├── config.yaml         # 实际配置(不提交git)
│   └── config.example.yaml # 配置模板(提交git)
├── scripts/
│   └── check_concept_mapping.py  # 166行 概念映射季度检查
└── data/
    ├── concept_cache.json  # 离线概念缓存(增量更新)
    └── watchlist.json      # 自选股列表
```

---

## 📋 当前待完成清单

### ⏸️ 暂不实施（无可用数据源）
- 主力资金流替代方案
- 概念资金流替代方案
- 融资融券数据源
- 行业板块数据
- 大宗交易数据
- 行业估值对比

### 🔮 未来优化方向
- 概念过滤优化（品牌/政策/指数/重叠概念分类）
- 单元测试

---

## 📋 2026-08-03 概念选股修复: Playwright → HTTP API (v7)

### 问题
- `85293e6` 误删 `fetch_concept_stocks` HTTP方法，退路断了
- `d510f00`(v3.6) 将概念选股从 HTTP API 改为 Playwright(`fetch_concepts_batch`)
- Playwright 连续导航10个详情页触发滑块+IP级风控

### 修复
| # | 文件 | 改动 |
|---|------|------|
| 1 | `collectors/em_concept.py` | 恢复 `fetch_concept_stocks` HTTP方法(新增f21流通市值字段) |
| 2 | `plans/concept_analysis.py` | 从 `fetch_concepts_batch`(Playwright) 切回 `fetch_concept_list`+`fetch_concept_stocks`+`sleep(1)` |
| 3 | `plans/concept_analysis.py` | 同步 FILTER_KEYWORDS 与 `em_concept.py` 一致 |
| 4 | `collectors/em_concept.py` | 修正模块文档头: 主链路改为 HTTP API |
| 5 | `DESIGN.md` `README.md` `SKILL.md` `USAGE.md` | 文档同步: Playwright主链路 → HTTP API主链路 |

### 验证
- 3个概念端到端测试通过(核能核电/新能源/商业航天)
- 板块评分91分(加速期), 选股决策92-94分(精选期), 共振股1只
- HTTP API 11次请求, 不触发滑块
- 报告模板个性化定制
- 更多数据源接入（同花顺/雪球）

---

## v7.2 — 采样偏差修复 + 滑块检测 (2026-08-06)

### 问题
1. **涨幅分布严重失真**: `fetch_concept_stocks` 按涨幅排序(f3)取前100只 → 拿到的全是涨幅最高的股票 → 分布统计 above_7=98, below_0=0 (实际板块516只里肯定有下跌股)
2. **连涨数据"无下跌"**: 同样采样偏差导致, 非K线计算错误 (连涨天数逻辑本身正确, 已手动验证)
3. **HTTP API路径滑块不可见**: 东财对HTTP API的滑块拦截 = 直接TCP断开(RemoteDisconnected/Empty reply), 不返回验证页面, 代码无法自动检测

### 修复
| # | 文件 | 改动 |
|---|------|------|
| 1 | `collectors/em_concept.py` | `fetch_concept_stocks` 排序字段 f3(涨幅)→f6(成交额), 避免采样偏差 |
| 2 | `collectors/em_concept.py` | `fetch_concept_list`+`fetch_concept_stocks` 加 ConnectionError 自动重试1次 |
| 3 | `collectors/em_concept.py` | 新增 `_alert_captcha()`+`_reset_captcha_state()` — 连续断连≥2次时打印滑块验证提示, 成功后重置 |
| 4 | `collectors/em_concept.py` | 强制IPv4 (urllib3 allowed_gai_family) — push2的IPv6端点TLS握手成功但HTTP层返回Empty reply |
| 5 | `.gitignore` | `data/concept_cache.json` 从git track移除, 加入.gitignore (运行时数据不应入库) |
| 6 | `DESIGN.md` `PROGRESS.md` | 文档同步: f3→f6, 重试+滑块检测说明 |

### 验证
- 10概念×10次请求 = 100次HTTP API, 0失败
- 修复前: 半导体 below_0=0, 修复后: below_0=6 (成交额前100只含下跌股)
- 连涨天数计算正确 (莱伯泰科连涨4天, 新浪K线手动验证)
- 滑块触发→验证→恢复 流程验证通过

### 技术发现
- 东财push2 IPv6端点 (240e:e1:9600:209:1000::174) TLS握手成功但HTTP层Empty reply, IPv4正常
- 东财HTTP API滑块拦截 = RemoteDisconnected, 非验证页面 (Playwright路径才返回iframe)
- `wsc_checkuser_ok=1` Cookie字段 + IP通过验证后恢复