# 市场温度计·状态切换检测（market_regime）设计

2026-11-30 立项。目标：监控市场指标的**变化**（而非静态水平），检测状态切换点，输出对应应对剧本。
一期为**独立样板**（scripts/market_regime_sample.py 回放+当日检测），验证无误后再集成 daily_report（7g步）与复盘报告模板（无触发=末尾一行静默；有触发=顶部前置banner+末尾详情）。

## 一、数据源（全部已打印验证，2026-11-30）

| 数据 | 源 | 验证结果 | 历史深度 |
|---|---|---|---|
| 两市成交额 | 同花顺指数日K `d.10jqka.com.cn/v4/line/hs_1A0001(上证)/hs_399001(深成指)/01/<year>.js`（hexin-v, ths_board_hist._gen_v_cookie同法） | 11-30 上证10948.20亿+深成12289.24亿=23237.44亿，与review_history落盘**完全一致** | 219行/年，可跨年 |
| 涨跌家数/涨停/跌停/连板/指数涨跌 | 已有 `cache/review_history/YYYYMMDD.json` sentiment字段 | — | 仅10-29起（宽度无法回填，自然沉淀） |
| ATM IV + 期限结构 | 自算：option-tracker期权链快照（`~/projects/option-tracker/data/option_chain_*_YYYYMMDD_HHMMSS.json`，每日cron留档），BSM二分法反解ATM(mid价)IV | 11-30科创50 12月ATM IV=50.1%，期限结构12月50.1%>1月46.4%>3月42.3%（正常正挂） | 588000有43天/510050有41天快照，持续沉淀 |
| QVIX | akshare `index_option_50etf_qvix` | **2026-11-19起NaN断更，弃用**（自算IV替代） | — |
| 两融余额 | akshare `stock_margin_account_info`（全市场，亿元，T+1滞后正常） | 11-27融资余额21142.3亿 ✓ | 3400+行，长历史 |
| 股指期货基差 | 期货 `futures_zh_daily_sina('IF0')` + 现货腾讯指数K `web.ifzq.gtimg.cn kline sh000300`（东财index_zh_a_hist当日超时弃用） | IF0 11-30收4082.6，000300现货4114.32，基差-31.7 | IF0约2390行/现货640行 |
| ETF份额 | 上交所 `fund_etf_scale_sse(date=YYYYMMDD)` 可按日回填（510050/510300/510500/588000均在）；深交所 `fund_etf_scale_szse()` 无date参数**只能当日**（159915等深市ETF从上线日起自然沉淀） | 10-27 510050份额127.9亿份回填成功 ✓ | 沪市可回填60日 |

⚠ 口径红线：成交额只用同花顺指数K线（元→/1e8亿）；**严禁用新浪K线volume冒充成交额**（AGENTS.md既有红线）。
⚠ THS日K依赖hexin-v，与faketime互斥（周末补跑须真实时间）。

## 二、采集层 `collectors/market_extras.py`

- `fetch_daily_extras(date=None)` → dict：两融余额、IF0/现货收盘与基差、沪市四大ETF份额（+深市当日）、当日落盘 `cache/market_extras/YYYYMMDD.json`（git不提交）
- `backfill(days=60)`：成交额（THS指数K线，幂等）、两融（长历史一次拉取切片）、基差（同上）、ETF份额（SSE按日回填）→ 汇总写 `cache/market_extras/history.json`（date→指标dict）
- IV序列 `analysis/iv_series.py`：扫option-tracker快照目录，每日取最接近15:00的一份，算各到期月ATM IV（call/put mid价，BSM二分，r=2%）→ `cache/market_extras/iv_history.json`；同时算PCR（put/call成交量合计比，粗略情绪参考）
- 所有接口失败单项降级为None，不崩整体

## 三、检测器 `analysis/market_regime.py`（纯规则，无LLM，零token）

输入：近N日合成序列（review_history sentiment + market_extras history + iv_history）。输出：`{signals:[], resonance:str|None, playbook:str|None, quiet:bool}`

### 信号族（每族可产出0~n条signal：{family, name, level(info/warn/alert), detail, value}）

1. **量能台阶** volume_step：当日成交额突破近20日箱体[min,max]。上破且≥1.3×5日均量→「量能上台阶」；单日脉冲次日缩回→标"一日游"；连续2日站稳→"确认"。跌破箱底→「量能下台阶」
2. **量价形态翻转** vp_flip：每日归类四象限（放量涨/放量跌/缩量涨/缩量跌；放量=额≥1.1×5日均量），近3日主导象限被反向象限取代→报警（如缩量涨→放量跌=恶化）
3. **宽度翻转/连续恶化** breadth：上涨家数单日摆动>2500→「情绪翻转」；下跌家数连续≥3日>3000→「失血型阴跌」；上涨家数<800→极端恐慌（复用现有阈值）
4. **涨跌停生态斜率** limit_eco：跌停家数爬升加速度（前日<10且当日>20 / 前日<30且当日>50）；涨停>150=亢奋扩散；最高连板单日掉≥3级=情绪退潮领先
5. **IV变化** iv：ATM IV单日跳升>5个点=事件性恐慌（利于卖方）；IV处60日高位（>90分位）且回落中=降波窗口；**期限结构倒挂**（近月IV>远月+2个点）=短期事件定价；持续正挂陡峭化=长期悲观累积
6. **两融拐点** margin：融资余额日增减连续3日同向翻转（流入→流出=杠杆撤退助跌）；单日降幅>200亿=去杠杆加速
7. **基差变化速度** basis：贴水单日加深>0.5%=对冲挤兑；贴水快速收敛（前日贴水、当日转平水或收敛>60%）=空头平仓反弹动能
8. **ETF份额异动** etf_flow：510050+510300+510500+588000合计份额单日净增>2%（约50亿份级）=疑似国家队托底（A股特色反向信号）

### 共振判定 resonance（剧本）

- **底部点火**：量能上台阶 + （宽度亢奋 or IV高位快速回落 or 基差收敛）≥2族 → 机动仓分批、卖方策略占优
- **恐慌宣泄**：极端宽度（up<1000 or 跌停>50）+ IV跳升 + 放量 → 不割肉；IV高位卖虚值Put收租；等次日缩量确认
- **顶部亢奋**：涨停>150 + 量能上台阶连续 + 上涨家数>4500 → 持仓卖CC锁利、减仓纪律
- **阴跌失血**：量能下台阶/横缩 + 宽度连续恶化 + IV缓升或两融连续流出 → 不动作，低IV可买长期限Put保护
- ≥3族warn/alert同日触发但无明确剧本 → 「多信号切换」仅列明细

### 阈值全部集中在模块顶部常量区，回放校准后固化（初始值来自2026-11实际行情）。

## 四、样板与回放 `scripts/market_regime_sample.py`

- `--backfill` 先回填60日数据；`--replay N` 逐日回放最近N个交易日打印触发详情；默认输出当日检测文本摘要
- 校准目标：11-25应报「恐慌宣泄」（up=561/跌停43）、11-27+11-30应报「量能上台阶→底部点火/顶部亢奋」（额19998→23237，突破箱体）、国庆后1.5万亿段应报「阴跌失血」（宽度数据不足则量能+两融兜底）
- 输出HTML样板 `cache/market_regime_sample.html` 供确认视觉效果（集成时用）

## 五、集成计划（样板确认后，另行动手）

- daily_report.run() 7g步挂载（7f后、8落盘前），失败降级不阻塞；落盘review_history `regime` 字段（含待确认信号跨天追踪）
- 模板: quiet→末尾一行「🌡 市场温度：无状态切换信号」；触发→顶部banner（与个股逻辑警示区并列）+末尾详情区块（信号明细+剧本）
- **数值快照 (2026-12-02, 用户纠正"只体现无切换, 看不到各项实际数值")**: `build_values(rows,i)` 输出当日8族底层指标实际值+对比基准(成交额+5日均+20日箱体 / 宽度+涨跌停+连板 / IV+40日分位+期限斜率 / 两融±变动 / IF基差±昨比 / ETF份额±变动), 静默日与触发日**都渲染**为模板末尾chips行。⚠模板坑: `regime2.values`会命中dict的values()方法(同perf.items坑), 必须`regime2['values']`。
- cron prompt无需改（复用stock-review-daily），token零增量（纯规则）

### ✅ 集成已完成 (2026-12-02, 用户确认样板后实施)

- `analysis/market_regime.py` 新增 `attach_regime(result, verbose)`: 报告日期==今天时自动跑 market_extras.fetch_today() 增量采集(盘前/补跑历史日期跳过, 防过期数据写今日文件) + iv_series.rebuild() 幂等续算; 因量能台阶"待确认"依赖跨天state, 每次从头回放全序列(纯规则毫秒级); 任何失败只标 degraded 不抛异常。
- daily_report.run() 7g步挂载(7f后、8落盘前), 失败降级不阻塞。
- review_history 落盘新增 `market_regime` 字段(精简: signals只留family/name/level/detail + state_snapshot)。
- 模板: 触发→顶部彩色banner(剧本配色, 明细指向末尾)+末尾「🌡 市场温度计」详情区块; 静默→末尾一行"无状态切换信号"; 降级→标注原因。验证: 12-01真实数据渲染banner+明细✓, quiet路径单行✓。
- market_extras THS成交额接口加3次重试(2026-12-02实测hs_399001偶发502, 重试第2次恢复)。
- cron无需改(复用stock-review-daily 18:30), token零增量。
- 采集时区坑: fetch_today()在0点~15点之间跑会采到前一交易日数据并落成"今日"文件——attach_regime只在报告日==系统今日时调用它, 18:30 cron安全; 手动盘前补跑请显式--backfill。

## 六、进度记录

### 2026-12-02 数据修复 (用户复盘反馈5项)

- **成交额口径修正**: `build_series` 改为 review_history(新浪实时收盘)优先, market_extras(THS指数K线)仅历史日兜底。根因: 18:30 fetch_today 抓THS当日K线尚未终版(12-02抓到17439亿, 终版18183亿, 偏低743亿); review_history的total_amount收盘后即准。⚠此改动同时修正了量能台阶/量价象限等所有吃amount的信号的历史数据
- **两融/ETF份额T+1回退**: 当日报告时两融(T+1公布)、ETF份额(上交所当日清算后才出)拿不到当天值→build_values回退最近可得交易日值并标`asof`字段, 模板显示"截至MM-DD"(否则chips永远缺这两项)
- **IV/基差文案**: "40日分位"→"近40日N%分位·偏高/偏低"; "IF基差"→"IF期指贴水/升水N%"; 各chips加title悬浮解释(隐波/两融/基差/ETF含义)

### 2026-12-02 数值快照增强 (用户反馈: 静默日"无状态切换"看不到各项实际数值)

- ✅ `build_values(rows, i)`: 当日8族底层指标实际值+对比基准, 挂在detect_day结果`values`字段, attach_regime透传落盘
- ✅ 模板末尾chips行: 静默日/触发日都渲染(degraded除外); 旧落盘数据无values字段自动不渲染(向后兼容已测)
- ✅ 验证: 12-02真实数据 quiet日输出成交额17,439亿(5日均18,569/箱体13,051~23,237)+宽度3803↑/1597↓+IV48.3%(60分位/斜率+3.6)+基差-0.57% ✓; 12-01触发日 signals+values 共存 ✓; 部分指标None不崩 ✓
- 坑: 模板 `regime2.values` 命中dict.values()方法返回Undefined, 改 `regime2['values']` (与AGENTS.md既有`perf['items']`坑同源)

### 2026-12-01 一期+二期数据采集完成, 样板回放通过（待用户确认后集成）

- ✅ `collectors/market_extras.py`：60交易日回填成功（成交额/两融/基差/ETF份额SSE全覆盖60/60）
- ✅ `analysis/iv_series.py`：588000 43日 + 510050 41日 ATM IV序列（快照取最接近15:00一份）
- ✅ `analysis/market_regime.py` 8信号族 + `scripts/market_regime_sample.py` 样板/回放/HTML
- ✅ 60日回放校准结果（关键日全部符合预期）：
  - 10-29/10-30（大跌）→ 恐慌宣泄 ✓；11-06（上涨4868→758崩塌）→ 恐慌宣泄 ✓
  - 11-16~11-20（连续阴跌+11-20恐慌）→ 阴跌失血/恐慌宣泄 ✓（失血计数连续7日递增）
  - 11-25（up=561/跌停43）→ 恐慌宣泄 ✓；11-27（大涨+IV跳升）→ 多信号切换 ✓
  - 11-30（额23237亿破箱体）→ 底部点火 ✓（量能上台阶·待确认，12-01站稳则升级"确认"）
  - 平静日（9月中下旬/10月中）→ 基本静默或仅info级 ✓
- 🔧 回放中发现并修复的三个问题：
  1. **IV到期周伪影**：ATM月剩1天时T→0导致IV虚高（11-23曾算出78.9，实际12月合约49.4）——iv_series跟踪月改为剩余≥20天的最近月（全部近到期放宽到8天）
  2. **期限倒挂天天报警**：科创50 IV天然近月>远月（常态斜率+2~+6），绝对阈值失效——改为偏离自身15日基线≥2.5σ才报「陡峭化」
  3. **ETF份额噪音**：10月国家队持续申购期2%阈值天天触发——收紧到±5%且±50亿份双条件
  - IV日变化对比强制**同到期月**（跨日用iv_months同月IV），换月不产生假跳变
- ⏳ 待办（用户确认后）：集成daily_report 7g步 + 模板banner/末尾区块 + review_history落盘regime字段

## 七、边界与已知限制

- 宽度信号历史仅10-29起，回放早期日该族静默跳过（不视为"无信号"，标数据不足）
- ETF深市份额、PCR、IV期限结构均靠每日快照自然沉淀，前2~4周分位数类信号（IV 60日分位）用现有43天快照兜底
- 两融T+1滞后：当日报告只能用前一日两融，信号文案注明
- 基差用IF0主力（换月跳空需容忍，只做变化速度不做绝对水平）
- 数据文件（cache/market_extras/*、iv_history）git永不提交
