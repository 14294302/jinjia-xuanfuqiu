# 金宝 · 黄金日内助手 v1.7.0（2026-12-22）

## v1.7.0：改用浙商银行积存金（2026-12-22 16:12）

### 结论

- 现价、5 分钟K线、日线和模拟成交全部改用 **浙商银行积存金（CZB-JCJ）**，不再混用沪金 AU0 或伦敦金现；数据源切换后不再出现工作日 15:00 后停价或 XAU/AU0 基差跳变。历史 K 线实测缺口只有周末：周六 02:30 → 周一 09:05。
- 支付宝里买的是同一只银行积存金产品，但支付宝内部行情接口没有公开文档、需要应用登录态；本次使用京东金融对外公开的浙商积存金接口，不携带登录态。京东与支付宝是同一银行产品的两个代销渠道，价格可能因渠道买卖参考价或刷新时刻有细微差异。
- 旧账本完整备份到 `data/backups/masters_before_20261222_160812`。五位大师已按浙商数据从原起点 **2026-12-14 09:00、起点价 804.84、初始权益 4024.20** 重放，成交和收益因此改变。
- 起点时间和起点价保留用户原要求，没有改动；804.84 是原 AU0 起点价，浙商首根 09:05 K 线收盘 805.05、开盘 802.00，首根处有约 0.2 元的口径差，后续策略全部使用浙商数据。

### 接口与验证

- 实时报价：`GET https://api.jdjygold.com/gw2/generic/produTools/h5/m/getGoldPrice?goldCode=CZB-JCJ`，取 `resultData.data.lastPrice/openPrice/highPrice/lowPrice/preClose/tradeDateTime/name`。
- 产品信息：`POST https://api.jdjygold.com/gw2/generic/CfGoldWeb/h5/m/cfQueryGoldProductInfo`，`productSku=1961543816`，返回 `goldPriceQuoteTimePeriodList` 为 `00:00:00–23:59:59`；但 3000 根 K 线里周六 02:30 到周一 09:05 没有数据，实际银行周末休市。
- K线：`POST https://api.jdjygold.com/gw2/generic/hj/h5/m/getKlineAndIndicators`，JSON body：
  `{"productSku":"1961543816","kType":"m5","withHistory":true,"barCount":3000,"indicators":[]}`。
  `dots` 含 `tradeDateTime/openPrice/highPrice/lowPrice/closePrice/tradeVol/preClose`；16:09 实测 3000 根，覆盖 2026-12-07 16:15 至 2026-12-22 16:05；日线 `kType=day`、`barCount=500` 可回到 2025-04-01。`barCount` 最大 3000；`endTime` 参数实测被忽略。旧的 `cfGetQuotesPriceKLine` 对浙商返回空，`getTimeSharingInfo5Day` 只有 5 日，改用 `getKlineAndIndicators` 后解决历史窗口问题。
- 启动后缓存：`quote_CZB.json` 的 `source=jd_zheshang`；`bars5_CZB.json` 3000 根，`source=jd_zheshang`；`daily_CZB.json` 500 根。16:10 实测报价 776.3（高 785.51、低 776.22），5 秒内持续变化。
- 应用 16:09 重启后状态：`data_note=24h · 浙商银行积存金 · 京东金融`；界面状态芯片 `交易中 · 24h`，冒烟截图确认。
- 25 项单元测试通过。

### 重放结果

- 旧账本（AU0 口径）：HFT 6 笔 / 权益 4007.96；技术指标 6 笔 / 4006.82；K线形态 8 笔 / 4002.73；趋势突破 6 笔 / 3939.48；网格 4 笔 / 4011.95。
- 新账本（浙商K线）：HFT 8 笔 / 4015.84；技术指标 10 笔 / 4012.72；K线形态 24 笔 / 3982.90；趋势突破 8 笔 / 3974.51；网格 6 笔 / 4020.22。实际处理到 2026-12-22 16:05。
- 16:09 启动验证时应用 PID 46896，主窗口标题“金宝 · 一级金价悬浮球”；后续重启后 PID 会变化。

### 代码变更

- `config.json` / `config.py`：`symbol=CZB`、`realtime_source=jd_zheshang`，新增 `product_sku`、`gold_code`；`display_name` 改为浙商银行积存金。旧 AU0/XAU 字段保留为历史模式。
- `data_source.py`：新增京东浙商报价与K线解析、`jd_zheshang` 模式、首次全量/后续增量拉取、`data_source_from_config` 工厂；缓存仍按 symbol 分文件，AU0 旧缓存保留。
- `controller.py`：统一用工厂构造行情源；数据说明加“24h · 浙商银行积存金 · 京东金融”；浙商模式下允许用当日 5 分钟K线回补金价曲线。
- `market.py` / `state.py`：浙商报价源使用 24h 状态，交易时段仍受用户设定的 08:30–12:00、13:30–17:30 限制。
- `dashboard.py`：价格卡来源显示“24h · 京东金融”，成交量/持仓量按报价类产品显示 `--`；规则页更新为浙商统一口径。
- `tools/rebuild_masters.py`：按 config 选择行情源；缓存缺失时自动拉取；仍先备份旧账本再写新账本。
- `tests/test_core.py`：新增浙商报价、K线解析和 24h 状态测试；`tests/ui_probe.py` 改用配置工厂。

## v1.6.0 历史状态（已被上面替换）

- 账本起点已按用户要求改为 **2026-12-14 09:00（上周一开盘）**，起点价 804.84，初始权益 4024.20；五位大师从上周一盘前开始用归档 K 线重放，之后持续向前。
- 旧账本完整备份在 `data/backups/masters_before_20261222_142933`，没有删除。
- 新账本由 `tools/rebuild_masters.py --start "2026-12-14 09:00"` 生成；脚本先备份旧账本，再原子写 `inception.json`，重放五账户并同步逐日账本。
- 14:30 从启动项重启，日志确认加载 1027 根 K 线、记忆起点 2026-12-14 09:00，继续刷新行情。当前应用运行中。
- 14:30 重放结果：HFT 6 笔、技术指标 6 笔、K线形态 8 笔、趋势突破 6 笔、网格 4 笔。今天（12-22）K线形态、趋势突破、网格有成交，HFT 和技术指标今天仍为 0；这是行情没有给出它们入场信号，非额度/冷静期/现金拦截。HFT 等待 EMA4/EMA12 金叉，技术指标等待 MACD 金叉或超买止盈。

## 24 小时现价（2026-12-22 15:54）

- 沪金 5 分钟K线在 15:00–21:00 没有新报价，之前的球面在 15:00 后停在 778.32。
- 实时报价切到新浪 `hf_XAU`（伦敦金现，美元/盎司）和 `USDCNY`，按 `XAU × USDCNY × 0.03215` 折算成人民币元/克；配置项 `realtime_source=xau_cny`，要回退把值改成 `au0`。
- 现价、当日高低、盯市和当日曲线用 24h 折算价；5 分钟K线、日线、指标和模拟成交仍用沪金 AU0。24h 模式不再用 AU0 5m K线回补当日曲线，避免两个口径混线。
- 实测 15:53–15:54 球面报价从 775.3194 变到 775.0476，cache 里 `source=sina_xau_cny`，应用 PID 52088 已重启；22 项单元测试通过。
- 验证数据：`hf_XAU` 最新价、昨结、最高、最低字段为 `[0],[7],[4],[5]`；`USDCNY` 当前价在 `[8]`。

## 本轮已完成的功能

- **页面层级**：一级右下角 136px 金价悬浮球；二级点击展开的小面板；三级悬停五位投资大师榜；四级完整策略台。规则页、页脚、三级标题和窗口标题采用同一套名称。
- **一级悬浮球**：显示现价（大）、当日最高（上）、当日最低（下）；最高/最低优先用实时报价 high/low，缺失时用当日采样点回退。
- **二级小面板**：金价线有左侧纵轴、三条水平刻度线、短刻度和价格标签，曲线左侧留 38px；页脚“二级 小面板 · 悬停三级 · 点击四级”。
- **任务栏与底栏**：悬浮球、小面板、三级榜、提醒、策略台均设置 `-toolwindow`；策略台总览页正常状态字隐藏，仅在加载或异常时显示。
- **开机启动**：`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\GoldPet.lnk`，目标 `wscript.exe "…\start_gold_pet.vbs"`；已通过该快捷方式实际启动。`main.py` 用 `Local\GoldPetFloatingBall` 互斥量做单实例保护。
- **记忆**：`data/masters/inception.json` 存起点；`data/masters/masters/<key>.json` 存每位大师的现金/持仓/成交/逐日权益/最近 120 条决策；`data/masters/daily_returns.json` 汇总逐日收益。
- **持续收集**：5 分钟 K 线归档 `data/cache/bars5_AU0.json` 与接口返回合并，旧数据不被最近约 1022 根窗口覆盖；当前归档 1027 根。
- **每日收益**：当日最新权益 ÷ 上一自然日收盘权益 − 1；首日初始权益为基准。策略台卡片显示今日、近5日、累计；账本 daily 含 `day_return_pct`、`day_pnl`、`baseline_equity`。
- **图表**：净值曲线补记忆起点零收益点；短区间用 6 小时刻度，2～14 天用日期刻度，避免起点只有两天时横轴退化。
- **术语**：界面改用“大师总览/大师态度/五位大师模拟成交/大师筛选”；规则页用“五位投资大师”。

## 代码与文件

- `gold_pet/engine.py`：inception 起点、严格向前、start_index 重算、account_start_ts。
- `gold_pet/controller.py`：读取/建立起点，合并 K 线/日线归档，启动及新 K 线后同步账本。
- `gold_pet/masters.py`：Inception、MasterMemory、逐日利润和账本文件。
- `gold_pet/state.py`：today_return_pct、today_profit_cny，快照起点取 engine.account_start_ts。
- `gold_pet/dashboard.py`：今日收益标签、底栏状态字隐藏、工具窗口、大师叫法、记忆说明、规则页、净值曲线横轴。
- `gold_pet/pet_render.py`：136px 球和最高/最低、二级图纵轴、三级标题、二级页脚。
- `gold_pet/pet_window.py`、`strategy_popup.py`、`trade_toast.py`：`-toolwindow`。
- `main.py`：单实例互斥量。
- `tools/install_startup.ps1`：启动快捷方式安装/更新。
- `tools/rebuild_masters.py`：重设起点的重建工具，自动备份旧账本；必须先退出金宝。
- `tests/smoke_app.py`：三级截图等待绘制；无真实成交时用示例成交触发提醒截图。

## 验证状态

- 单元测试 21 项通过。
- 冒烟通过；卡片正文 200 < 可用 228，无裁切；一级球、二级小面板、三级榜、提醒、四级总览/净值截图更新。
- 已用启动项实际启动，日志恢复新起点；实际悬浮球窗口 exstyle=0x88，任务栏无按钮。
- 已重复通过启动项启动，单实例保护生效。
- 新起点后截图显示：起点 12-14/804.84、初始权益 4024.20；各大师累计收益和今日操作都有数据。
- 14:20（旧起点后）此前验证过首根 K 线记账；新起点重放后，交易日、净值、成交和每日收益均正常。

## 已知限制

- 新浪 5 分钟接口单次最多约 1022 根；当前归档覆盖 2026-12-09 09:55 至 2026-12-22 14:25（1027 根），包含起点前的预热点和上周一之后的数据。
- 5 分钟线条数与行情发布时间相关；新 K 线会在下一次轮询补处理。
- 无崩溃自动拉起守护进程；登录自启，右键菜单退出；同会话重复启动会被单实例拦掉。
- 当前 HFT 和技术指标今天没有新增成交，是因为空仓且没有给出买点；如果要求五家每天必须交易，需要另行放宽策略条件。
