# 家庭理财（Wealth）插件 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在「窝（Wo）」的 FastAPI 后端与 Flutter 手机端新增 `wealth`（家庭理财）插件，打通「记账 → 家庭理财 → 退休倒计时」闭环，提供可自定义资产配置比例、场内外持仓穿透与截图批量识别更新、国内直连 ETF/指数估值与五档红绿灯规则引擎、以及由本地 Antigravity（Gemini 4 Neon）定时/按需推送到国内云端服务器的 AI 宏观新闻研报与决策日志体系。

**Architecture:**
- **后端（FastAPI + SQLModel + PostgreSQL + Alembic）**：遵循现有插件架构（`backend/app/plugins/wealth/`），与 `accounting`（近 6 个月平均开支 → 动态安全垫）和 `retirement`（总存款/负债/月结余 → 发薪日分配与净资产联动）跨插件只读集成；复用 `app.services.ai.ai_complete_vision` 实现持仓截图批量识别草稿；新增 `X-Wealth-Agent-Token` 鉴权的快照导出与研报推送端点，支持 Mac 端 Antigravity 零 API 费推送研报并触发 JPush 通知，同时兼容家庭内已配置的文本 AI 作为手机端即时兜底。
- **前端（Flutter + Material 3 日落影院主题）**：在 `lib/features/plugins/wealth/` 新增 4 Tab 页面（总览 / 持仓 / 估值信号 / 研报日志）与配置编辑、持仓编辑、截图批量核对入库页，严格遵守 `AGENTS.md` 中的 `MemberAvatar` 真实头像与列表静默刷新（不闪屏）约束。
- **Mac 侧 Agent 同步助手（`tool/wealth_agent_sync.py` + `docs/wealth-agent-workflow.md`）**：纯 Python 标准库脚本，负责从国内云端服务器拉取脱敏持仓与估值快照，并将 Antigravity（Gemini 4 Neon）结合宏观/政策/流动性/资金面新闻生成的结构化研报回写至云端。

**Tech Stack:** Python 3.12, FastAPI, SQLModel, SQLAlchemy Async, Alembic, httpx, pytest, Flutter 3.27+, Material 3, `image_picker` / `flutter_image_compress` (已有), PostgreSQL.

**Local Toolchain Note:** 本机目前默认 PATH 未安装 `uv` / `flutter`（仅检测到 Python 3.12）；测试与静态检查命令在具备 `uv` 与 `flutter` 的环境中运行，若在当前机器先编写代码，可通过 `python3 -m py_compile` 校验后端语法，待配置好 `uv` / `flutter` 环境后运行完整 `pytest`、`ruff` 与 `flutter analyze`。

---

## 文件结构总览

### 后端新增与修改
- Modify: `backend/app/plugins/registry.py` — 在 `ColorToken` 中增加 `"wealth"`
- Modify: `backend/app/plugins/__init__.py` — 导入并注册 `wealth` 插件
- Modify: `backend/app/core/config.py` — 新增 `wealth_sync_enabled`、`wealth_sync_poll_seconds`、`wealth_agent_token`、`wealth_market_timeout_seconds`
- Modify: `backend/app/main.py` — 在 `lifespan` 中挂载 `run_wealth_sync_loop`
- Modify: `backend/.env.example` — 补充 `WEALTH_*` 环境变量注释
- Create: `backend/alembic/versions/f6a7b8c9d0e1_p41_wealth_plugin.py` — 创建 5 张 `wealth_*` 表（`down_revision = "e4f5a6b7c8d9"`）
- Create: `backend/app/plugins/wealth/__init__.py` — 插件注册入口
- Create: `backend/app/plugins/wealth/manifest.py` — 插件元数据与通知类型声明
- Create: `backend/app/plugins/wealth/models.py` — 5 张核心表与全部 Pydantic 请求/响应模型
- Create: `backend/app/plugins/wealth/rules.py` — 纯函数量化规则引擎（五档估值红绿灯、ERP、QDII 溢价红线、黄金乖离、安全垫、穿透合并、发薪日分配、再平衡偏离、旧仓退出提示）
- Create: `backend/app/plugins/wealth/valuation.py` — 国内可直连行情/估值拉取器（东方财富/天天基金/中国债券信息网公开接口 + 可注入客户端 + 容错降级）
- Create: `backend/app/plugins/wealth/scanner.py` — 持仓截图批量视觉识别（复用 `ai_complete_vision`，支持多图去重与已有持仓智能匹配）
- Create: `backend/app/plugins/wealth/service.py` — 仪表盘聚合、跨插件联动 `accounting`/`retirement`、首页卡片 `preview_hook`、默认观察清单/配置初始化、研报发布与 JPush 推送、手机端家庭 AI 兜底生成
- Create: `backend/app/plugins/wealth/routes.py` — 家庭成员接口 + `X-Wealth-Agent-Token` Agent 快照与研报推送接口
- Create: `backend/app/plugins/wealth/reminders.py` — 后台行情估值定时同步与极度低估/溢价预警通知循环
- Create: `backend/tests/test_wealth_rules.py` — 规则引擎纯单测
- Create: `backend/tests/test_wealth_scanner.py` — 截图批量解析、重叠去重与持仓匹配单测
- Create: `backend/tests/test_wealth_api.py` — 端到端 API 集成测试（CRUD、配置校验、跨插件安全垫、批次导入、Agent Token 鉴权推送研报、权限隔离）

### Mac 侧同步工具与文档
- Create: `tool/wealth_agent_sync.py` — 纯标准库命令行工具（`pull-snapshot` / `push-briefing`）
- Create: `docs/wealth-agent-workflow.md` — Antigravity（Gemini 4 Neon）定时/手动产出家庭理财研报的标准 SOP（4 类新闻信噪比清单 + JSON 输出契约）

### Flutter 手机端新增与修改
- Modify: `lib/theme/wo_tokens.dart` — 新增 `wealthLight` / `wealthDark` 及 `WoColors.wealth`
- Modify: `lib/theme/color_token.dart` — 映射 `'wealth'` 颜色 token
- Modify: `lib/widgets/wo_cinema.dart` — `woPluginIcon('wealth') => Icons.savings_outlined`
- Modify: `lib/data/models.dart` — 新增 Wealth 领域数据模型
- Modify: `lib/data/wo_api.dart` — 新增 Wealth 全部 API 调用（含多图/单图截图上传扫描）
- Modify: `lib/features/plugins/plugin_pages.dart` — 注册 `'wealth': _wealthPage`
- Create: `lib/features/plugins/wealth/wealth_common.dart` — 金额/百分比格式化、红绿灯标签与渠道/分组映射
- Create: `lib/features/plugins/wealth/wealth_page.dart` — 4 Tab 主壳（总览 / 持仓 / 估值信号 / 研报日志）与静默刷新联动
- Create: `lib/features/plugins/wealth/wealth_overview_view.dart` — 安全垫进度条、5 大类目标 vs 实际配比、发薪日行动卡、最新研报摘要卡
- Create: `lib/features/plugins/wealth/wealth_config_page.dart` — 资产配置比例（实时校验合计 100%）、安全垫参数、估值阈值与 QDII 溢价红线设置页
- Create: `lib/features/plugins/wealth/wealth_holdings_view.dart` — 穿透分组持仓、多头重复与 C 类费率提示、旧仓退出区、独立个股隔离区、手动新增与截图批量识别入口
- Create: `lib/features/plugins/wealth/wealth_holding_edit_page.dart` — 单条持仓新建/编辑页
- Create: `lib/features/plugins/wealth/wealth_scan_review_page.dart` — 截图识别草稿核对页（显示匹配到的旧持仓新旧对比、勾选修改并一键批量入库）
- Create: `lib/features/plugins/wealth/wealth_signals_view.dart` — 估值观察清单、五档红绿灯、PE/PB/ERP/MA250/QDII溢价率展示、手动刷新与标的管理
- Create: `lib/features/plugins/wealth/wealth_briefings_view.dart` — AI 研报时间线、研报详情、决策日志记录（带 `MemberAvatar`）与手机端家庭 AI 兜底触发
- Modify: `CHANGELOG.md` & `pubspec.yaml` — 按 `AGENTS.md` 规范记录新版本 `2.2.0+58` 更新条目

---

### Task 1: 后端插件骨架、配置项、数据模型与 Alembic 迁移

**Files:**
- Modify: `backend/app/plugins/registry.py:27-44`
- Modify: `backend/app/core/config.py:163-170`
- Modify: `backend/.env.example:20-31`
- Create: `backend/app/plugins/wealth/models.py`
- Create: `backend/app/plugins/wealth/manifest.py`
- Create: `backend/alembic/versions/f6a7b8c9d0e1_p41_wealth_plugin.py`

- [ ] **Step 1: 在 `registry.py` 增加 `"wealth"` color token，并在 `config.py` & `.env.example` 增加 `wealth_*` 配置项**

在 `backend/app/plugins/registry.py` 的 `ColorToken` Literal 中加入 `"wealth"`；在 `backend/app/core/config.py` 的 `Settings` 中加入：

```python
    # ---- Wealth (家庭理财) -------------------------------------------------
    # Background loop refreshing ETF quotes & index valuations on China mainland
    # public endpoints and emitting deep-green / high-premium alerts.
    wealth_sync_enabled: bool = False
    wealth_sync_poll_seconds: float = 3600.0
    wealth_market_timeout_seconds: float = 12.0
    # Shared secret guarding external Antigravity agent snapshot/briefing sync
    # endpoints (`X-Wealth-Agent-Token`). Empty = external sync disabled (403).
    wealth_agent_token: str = ""
```

- [ ] **Step 2: 创建 `backend/app/plugins/wealth/manifest.py`**

```python
"""Family wealth (家庭理财) plugin manifest."""

from app.plugins.registry import DefaultLayout, Permission, PluginManifest

MANIFEST = PluginManifest(
    id="wealth",
    name="家庭理财",
    description_short="宽基配置、估值红绿灯与 AI 宏观简报",
    description_long=(
        "面向家庭的纪律化理财助手：自定义大类资产目标比例，统一穿透场内券商与场外基金持仓，"
        "支持截图一键识别更新；自动追踪宽基估值分位、股债性价比与 QDII 溢价红线，"
        "联动记账与退休倒计时给出每月发薪日分配建议，并沉淀 AI 宏观研报与决策日志。"
    ),
    emoji="📊",
    category="finance",
    color_token="wealth",
    version="0.1.0",
    publisher="Wo Studio",
    default_layout=DefaultLayout(cw=2, ch=2),
    permissions=(
        Permission(code="members.read", label="读取家庭成员列表"),
    ),
    multi_instance=False,
    notification_types=("wealth_briefing_published", "wealth_signal_alert"),
)
```

- [ ] **Step 3: 创建 `backend/app/plugins/wealth/models.py`**

包含以下 5 张表（所有金额列使用独立 `Column(Numeric(14, 2))` 工厂函数，JSON 列使用 `Column(JSON)`，主键 UUID7，全部按 `family_id` 隔离）：
1. `WealthConfig` (`wealth_configs`)：安全垫参数（`emergency_fund_target`, `living_expense_months`）、`monthly_invest_ratio`、`rebalance_drift_pct`、`qdii_max_premium_pct`、`target_allocations`（默认 35/30/15/10/10，可在 App 自由修改增删）、`valuation_thresholds`（默认 20/40/70/80 与 ERP 80）。
2. `WealthHolding` (`wealth_holdings`)：场内/场外/银行持仓（`name`, `code`, `channel`, `share_class`, `bucket`, `owner_label`, `market_value`, `cost_basis`, `holding_pnl`, `shares`, `unit_cost`, `current_price`, `exit_target_note`, `auto_dca_active`）。
3. `WealthWatchItem` (`wealth_watchlist`)：估值观察清单（`code`, `name`, `bucket`, `valuation_kind`, `index_code`, `latest_price`, `change_pct`, `pe`, `pe_percentile_10y`, `pb`, `pb_percentile_10y`, `dividend_yield`, `china_10y_yield`, `erp_pct`, `erp_percentile_10y`, `ma250_deviation_pct`, `qdii_premium_pct`, `signal_level`, `dca_multiplier`, `signal_reason`, `data_source`, `last_synced_at`）。
4. `WealthBriefing` (`wealth_briefings`)：AI 宏观研报（`period_label`, `title`, `market_temperature`, `summary`, `news_highlights`, `action_items`, `legacy_exit_notes`, `risk_warnings`, `raw_markdown`, `model_name`, `source`）。
5. `WealthDecision` (`wealth_decisions`)：家庭投资决策日志（`briefing_id`, `holding_id`, `action_type`, `target_name`, `amount`, `rationale`, `snapshot_signal`, `executed_at`, `created_by`），`WealthDecisionRead` 与 `WealthHoldingRead` / `WealthBriefingRead` 均按 `AGENTS.md` 注入 `creator_name` / `creator_emoji` / `creator_avatar_url`。

- [ ] **Step 4: 创建 Alembic 迁移 `backend/alembic/versions/f6a7b8c9d0e1_p41_wealth_plugin.py`**

`revision = "f6a7b8c9d0e1"`, `down_revision = "e4f5a6b7c8d9"`，在 `upgrade()` 中依次创建 `wealth_configs`、`wealth_holdings`、`wealth_watchlist`、`wealth_briefings`、`wealth_decisions` 及全部外键与 `family_id` / `code` / `created_at` 索引，并在 `downgrade()` 中逆序安全删除。

- [ ] **Step 5: 校验语法并提交**

Run: `python3 -m py_compile backend/app/plugins/wealth/models.py backend/app/plugins/wealth/manifest.py backend/alembic/versions/f6a7b8c9d0e1_p41_wealth_plugin.py`
Expected: exit code 0

```bash
git add backend/app/plugins/registry.py backend/app/core/config.py backend/.env.example backend/app/plugins/wealth/models.py backend/app/plugins/wealth/manifest.py backend/alembic/versions/f6a7b8c9d0e1_p41_wealth_plugin.py
git commit -m "feat(wealth): add backend models, manifest, config and migration"
```

---

### Task 2: 纯 Python 量化规则引擎（`rules.py`）与单测

**Files:**
- Create: `backend/app/plugins/wealth/rules.py`
- Test: `backend/tests/test_wealth_rules.py`

- [ ] **Step 1: 编写覆盖全部规则边界的单元测试 `backend/tests/test_wealth_rules.py`**

覆盖测试用例：
1. `test_cn_index_five_level_signals`：校验 `deep_green`（PE/PB < 20% 且 ERP >= 80%，倍率 1.5x）、`light_green`（20%~40%，1.0x）、`yellow`（40%~70%，0.5x）、`orange`（70%~80%，0.0x）、`red`（> 80%，0.0x 阶梯止盈）。
2. `test_qdii_premium_redline_overrides_buy`：标普500 估值合理，但 `qdii_premium_pct = 3.8%` 超过 2.5% 红线时，强制降级为 `orange`/`red` 并给出溢价警示、倍率归 0。
3. `test_gold_ma250_deviation_signal`：黄金不看 PE，按 250 日均线乖离率判断（乖离 > +15% 提示勿追高，<= +3% 企稳可分批补仓）。
4. `test_allocation_penetration_and_warnings`：穿透合并 3 只红利低波 + 2 只自由现金流 + 2 只恒生科技 + 2 只有色金属，正确识别多头重复提醒与 C 类份额高费率提醒；正确将 `legacy_exit` 和 `satellite_isolated` 与核心投资池区分核算。
5. `test_safety_cushion_and_payday_allocation`：月开支 7,000、应急目标 200,000 → 安全垫 242,000；当安全垫达标且本月可投 40,000 时，按低配缺口优先分配给未亮红灯的核心大类（如 A 股宽基、海外宽基、黄金），不给高估红灯或超配大类分配新钱；当安全垫不足时优先补安全垫。
6. `test_validate_target_allocations_sum_100`：配置比例之和非 100% 时抛出校验错误。

- [ ] **Step 2: 实现 `backend/app/plugins/wealth/rules.py`**

实现纯函数（全部使用 `Decimal`，无 DB/网络副作用）：
- `DEFAULT_TARGET_ALLOCATIONS`（35% 固收 / 30% A股宽基 / 15% 红利现金流 / 10% 海外宽基 / 10% 黄金）与 `DEFAULT_VALUATION_THRESHOLDS`
- `validate_target_allocations(buckets)`
- `evaluate_watch_signal(item, thresholds, qdii_max_premium_pct) -> SignalEvaluation`
- `detect_holding_warnings(holdings) -> list[HoldingWarning]`（检测：同类多头重复持有、C 类份额长期持有费率提醒、旧仓仍开启自动定投提醒）
- `compute_bucket_breakdown(holdings, target_allocations, drift_pct, cash_pool) -> AllocationAnalysis`（穿透合并各核心大类当前市值、占比、偏离度、是否触发再平衡，同时独立统计 `legacy_exit` 与 `satellite_isolated`）
- `compute_payday_plan(monthly_surplus, invest_ratio, safety_shortfall, breakdown, bucket_signals) -> PaydayPlan`（给出安全垫补齐额 + 本月按低配缺口与红绿灯权重算出的具体各桶建议投入金额）

- [ ] **Step 3: 验证语法/单测并提交**

Run: `python3 -m py_compile backend/app/plugins/wealth/rules.py backend/tests/test_wealth_rules.py`（有 `uv` 环境时运行 `cd backend && uv run pytest tests/test_wealth_rules.py -v`）
Expected: PASS

```bash
git add backend/app/plugins/wealth/rules.py backend/tests/test_wealth_rules.py
git commit -m "feat(wealth): add pure quantitative valuation and allocation rules engine"
```

---

### Task 3: 国内直连行情估值拉取器（`valuation.py`）与定时同步循环（`reminders.py`）

**Files:**
- Create: `backend/app/plugins/wealth/valuation.py`
- Create: `backend/app/plugins/wealth/reminders.py`
- Modify: `backend/app/main.py:22-70`

- [ ] **Step 1: 实现 `backend/app/plugins/wealth/valuation.py`**

设计面向国内云端服务器零代理直连的轻量行情与指标抓取器（仅使用项目已有 `httpx`，不引入脆弱重型依赖）：
- **默认核心观察池种子 `DEFAULT_WATCHLIST`**：
  - `510300` 沪深300ETF（`cn_broad`, `cn_index`, index `000300`）
  - `512050` 中证A500ETF（`cn_broad`, `cn_index`, index `000510`）
  - `563020` 红利低波ETF（`dividend_fcf`, `dividend_index`, index `H30269`）
  - `159201` 自由现金流ETF（`dividend_fcf`, `dividend_index`, index `980092`）
  - `513500` 标普500ETF（`overseas_broad`, `qdii_index`, index `SPX`）
  - `513100` 纳指ETF（`overseas_broad`, `qdii_index`, index `NDX`）
  - `518880` 黄金ETF（`gold`, `gold`, index `AU9999`）
  - `513010` 恒生科技ETF（`legacy_exit`, `qdii_index`, index `HSTECH`）
- **数据采集方法（支持注入 `httpx.AsyncClient` 便于测试 Mock）**：
  - 东方财富公开行情接口拉取 ETF 最新价、涨跌幅、IOPV（实时计算 `qdii_premium_pct = (price - iopv) / iopv * 100`）及最近 250 个交易日 K 线计算 `ma250_deviation_pct`；
  - 东方财富/中证公开估值接口与十年期国债收益率拉取 PE、PB、股息率、`china_10y_yield` 并计算 `erp_pct = 100 / pe - china_10y_yield`；
  - 任何单一上游超时或字段缺失时**优雅降级保留上次有效估值**，绝不让同步任务崩溃，同时支持用户在 App 或由本地 Agent 补充/覆盖 PE/PB 10 年历史分位。

- [ ] **Step 2: 实现 `backend/app/plugins/wealth/reminders.py` 并挂载到 `backend/app/main.py`**

- `sync_family_watchlist(session, family_id, http_client=None)`：更新行情估值 → 调用 `rules.evaluate_watch_signal` 重算红绿灯 → 若某核心标的首次进入 `deep_green`（极度低估）或 `qdii_premium_pct` 突破红线，通过 `notification_service.notify_family(..., notification_type="wealth_signal_alert")` 发送去重提醒（按自然日幂等）。
- `run_wealth_sync_loop(stop)`：在 `backend/app/main.py` 的 `lifespan` 中受 `settings.wealth_sync_enabled` 控制启动。

- [ ] **Step 3: 验证语法并提交**

Run: `python3 -m py_compile backend/app/plugins/wealth/valuation.py backend/app/plugins/wealth/reminders.py backend/app/main.py`
Expected: exit code 0

```bash
git add backend/app/plugins/wealth/valuation.py backend/app/plugins/wealth/reminders.py backend/app/main.py
git commit -m "feat(wealth): add China-accessible ETF valuation fetcher and sync loop"
```

---

### Task 4: 持仓截图批量视觉识别（`scanner.py`）与单测

**Files:**
- Create: `backend/app/plugins/wealth/scanner.py`
- Test: `backend/tests/test_wealth_scanner.py`

- [ ] **Step 1: 编写 `backend/tests/test_wealth_scanner.py`**

覆盖：
1. 解析券商持仓截图返回的 JSON 数组（如华安黄金 `518880` 市值 15092、盈亏 -1915、份额 2000、保本价 8.504、现价 7.546）。
2. 解析支付宝两张有重叠的基金持仓截图（如 `广发电力公用事业ETF联接A` 和 `天弘中证工业有色金属主题ETF...` 同时出现在两张图里），自动按 `(channel, code 或 规范化名称)` 去重，不重复生成两条记录。
3. 智能推荐 `bucket` 归类（红利低波/自由现金流 → `dividend_fcf`，沪深300/中证A500 → `cn_broad`，标普/纳指 → `overseas_broad`，黄金 → `gold`，电力/有色/军工/创业板/恒生科技 → `legacy_exit`）与 `share_class`（识别后缀 `C` 标为 `class_c`，联接 `A` 标为 `class_a`，6 位场内代码标为 `etf`）。
4. 与家庭已有持仓 `existing_holdings` 做模糊匹配，输出 `matched_holding_id` 和旧市值对比，方便用户在确认页一键覆盖更新而不是重复新增。

- [ ] **Step 2: 实现 `backend/app/plugins/wealth/scanner.py`**

参照 `backend/app/plugins/accounting/receipt.py` 风格：
- 调用 `ai_complete_vision(session=session, family_id=family_id, ai_type="multimodal", ...)`；
- 支持一次传入 1~6 张截图，逐张识别后合并去重；
- 绝不自动落库，只返回 `HoldingScanResponse(items=[HoldingScanDraft...], warnings=[...])` 给前端核对页确认后再走 `POST /holdings/batch-upsert` 一次性入库。

- [ ] **Step 3: 验证并提交**

Run: `python3 -m py_compile backend/app/plugins/wealth/scanner.py backend/tests/test_wealth_scanner.py`
Expected: exit code 0

```bash
git add backend/app/plugins/wealth/scanner.py backend/tests/test_wealth_scanner.py
git commit -m "feat(wealth): add multimodal holding screenshot batch scanner"
```

---

### Task 5: 后端核心业务服务（`service.py`）、REST 路由（`routes.py`）、插件注册与集成测试

**Files:**
- Create: `backend/app/plugins/wealth/service.py`
- Create: `backend/app/plugins/wealth/routes.py`
- Create: `backend/app/plugins/wealth/__init__.py`
- Modify: `backend/app/plugins/__init__.py`
- Test: `backend/tests/test_wealth_api.py`

- [ ] **Step 1: 实现 `backend/app/plugins/wealth/service.py`**

核心能力：
- `get_or_init_config(session, family_id)`：首次访问自动初始化默认配置（35/30/15/10/10、20w 应急 + 6 个月生活费）并初始化 `DEFAULT_WATCHLIST`。
- `cross_plugin_cashflow(session, family_id)`：
  - 读取 `accounting` 最近 6 个自然月的实际支出均值（若无历史月度数据则回退 `get_budget`）；
  - 读取 `retirement` 的 `compute_dashboard` 拿到总存款、公积金、负债、月收入、月供、月结余；
  - 得出当前安全垫需求 `safety_target = emergency_fund_target + avg_monthly_expense * living_expense_months` 与安全垫覆盖状态。
- `compute_dashboard(session, family_id)`：聚合安全垫、5 大类穿透配比与偏离度、旧仓退出区、独立个股隔离区、发薪日分配方案、全部预警提醒、最新一期 AI 研报摘要与总市值/总盈亏。
- `build_agent_snapshot(session, family_id)`：输出给 Mac 端 Antigravity（Gemini 4 Neon）的**脱敏快照 JSON**（含配置比例、大类当前比例与偏离、估值观察清单红绿灯、旧仓状态、安全垫状态、发薪日预算，不含任何个人手机号/账号隐私）。
- `publish_briefing(session, family_id, payload, created_by=None, notify=True)`：写入 `wealth_briefings` 并在 `notify=True` 时发 `wealth_briefing_published` 家庭通知（接入极光推送）。
- `generate_briefing_with_family_ai(session, family_id, actor_id)`：手机端备用通道，基于 `build_agent_snapshot` 调用 `ai_complete_text(..., ai_type="text")` 生成即时简报。
- `preview_hook(session, ip, _viewer_id)`：首页卡片显示当前市场温度（如 `偏低估 · 可定投` / `平衡持有`）与次行提示（如 `安全垫已满 · 待分配 ¥40,000` 或 `有新 AI 研报`）。

- [ ] **Step 2: 实现 `backend/app/plugins/wealth/routes.py`、`__init__.py` 并导入到 `backend/app/plugins/__init__.py`**

路由前缀 `/families/{family_id}/plugins/wealth`：
- `GET /dashboard` — 家庭理财总览仪表盘
- `GET /config` / `PUT /config` — 读取与修改所有配置比例/安全垫/阈值（成员可用，校验核心比例总和 100%）
- `GET /holdings` / `POST /holdings` / `PUT /holdings/{id}` / `DELETE /holdings/{id}` — 持仓 CRUD
- `POST /holdings/scan` — 上传 1~6 张持仓截图返回 AI 识别草稿与匹配差异
- `POST /holdings/batch-upsert` — 用户核对后一键批量新建/更新持仓
- `GET /watchlist` / `POST /watchlist` / `PUT /watchlist/{id}` / `DELETE /watchlist/{id}` / `POST /watchlist/refresh` — 估值观察清单管理与手动触发行情刷新
- `GET /briefings` / `GET /briefings/{id}` / `POST /briefings` / `DELETE /briefings/{id}` — AI 研报查询/手录/删除
- `POST /briefings/generate` — 手机端调用家庭已配置 AI 即时生成简报（兜底通道）
- `GET /decisions` / `POST /decisions` / `DELETE /decisions/{id}` — 家庭投资决策日志
- **Agent 专用同步端点（`X-Wealth-Agent-Token` 鉴权，参考 `app_release.py`）**：
  - `GET /agent/snapshot` — 供 Mac 端 Antigravity 拉取脱敏快照
  - `POST /agent/briefings` — 供 Mac 端 Antigravity 推送 Gemini 4 Neon 研报并自动触发手机推送通知
  - `POST /agent/watchlist-metrics` — 供 Mac 端同步补充指数 10 年 PE/PB/ERP 历史分位

- [ ] **Step 3: 编写 `backend/tests/test_wealth_api.py` 集成测试并提交**

覆盖完整生命周期：首次访问自动初始化默认配置与观察清单 → 修改配置比例（含非法比例之和返回 422）→ 创建/更新/批量入库持仓 → 联动 `accounting` 与 `retirement` 校验安全垫与发薪日分配 → 校验 `X-Wealth-Agent-Token` 错误返回 401、正确可拉取快照与推送研报并入库 → 决策日志记录带真实头像字段 → 跨家庭访问返回 403。

Run: `python3 -m py_compile backend/app/plugins/wealth/service.py backend/app/plugins/wealth/routes.py backend/app/plugins/wealth/__init__.py backend/tests/test_wealth_api.py`

```bash
git add backend/app/plugins/wealth/ backend/app/plugins/__init__.py backend/tests/test_wealth_api.py
git commit -m "feat(wealth): add wealth service, REST routes, agent sync endpoints and API tests"
```

---

### Task 6: Mac 侧 Antigravity 同步脚本与 AI 理财研报 SOP 文档

**Files:**
- Create: `tool/wealth_agent_sync.py`
- Create: `docs/wealth-agent-workflow.md`

- [ ] **Step 1: 创建 `tool/wealth_agent_sync.py`**

纯 Python 3.12 标准库（`urllib.request` + `argparse` + `json` + `ssl`），零第三方依赖，支持：
- `python3 tool/wealth_agent_sync.py pull-snapshot --base-url ... --family-id ... --token ...`（或从 `WO_WEALTH_BASE_URL` / `WO_WEALTH_FAMILY_ID` / `WO_WEALTH_AGENT_TOKEN` 读取，支持自签 CA 证书路径 `--ca-cert assets/certs/wo_ca.crt`）；
- `python3 tool/wealth_agent_sync.py push-briefing --file briefing.json`（校验必填字段后 POST 到国内云端服务器）；
- `python3 tool/wealth_agent_sync.py push-metrics --file metrics.json`（可选补充 10 年历史估值分位）。

- [ ] **Step 2: 创建 `docs/wealth-agent-workflow.md`**

沉淀固定工作流 SOP（可直接配合 Antigravity `/schedule` 定时执行或对话触发）：
1. 拉取云端脱敏持仓与估值快照；
2. 固定检索 4 类高信噪比财经新闻（中国央行与财政宏观政策/硬数据、美联储与美债汇率全球流动性、宽基 ETF 与南北向资金面、宽基权重盈利趋势与旧持仓周期动态），屏蔽短线小作文与情绪标题党；
3. 结合快照与新闻输出严格符合 `WealthBriefingAgentCreate` Schema 的中文简报；
4. 调用 `tool/wealth_agent_sync.py push-briefing` 推送至国内云端并触发手机 JPush 通知。

- [ ] **Step 3: 校验脚本 `--help` 并提交**

Run: `python3 tool/wealth_agent_sync.py --help`
Expected: prints usage for `pull-snapshot`, `push-briefing`, `push-metrics` with exit code 0

```bash
git add tool/wealth_agent_sync.py docs/wealth-agent-workflow.md
git commit -m "feat(wealth): add Mac Antigravity agent sync CLI and briefing workflow doc"
```

---

### Task 7: Flutter 主题色、图标、数据模型与 API 客户端接入

**Files:**
- Modify: `lib/theme/wo_tokens.dart`
- Modify: `lib/theme/color_token.dart`
- Modify: `lib/widgets/wo_cinema.dart:115-133`
- Modify: `lib/data/models.dart`
- Modify: `lib/data/wo_api.dart`
- Modify: `lib/features/plugins/plugin_pages.dart`

- [ ] **Step 1: 添加 `wealth` 配色（暖青铜橄榄金，与 `money` 暖金及 `retire` 海松青区分）与图标映射**

- `WoTokens.wealthLight = Color(0xFFD4DAC0)` / `WoTokens.wealthDark = Color(0xFF2B2D21)`
- `color_token.dart` 增加 `case 'wealth': return wealth;`
- `wo_cinema.dart` 增加 `'wealth' => Icons.savings_outlined,`

- [ ] **Step 2: 在 `lib/data/models.dart` 新增全部 Wealth 模型**

`WealthBucketTarget`, `WealthValuationThresholds`, `WealthConfig`, `WealthHolding`, `WealthHoldingScanDraft`, `WealthHoldingScanResult`, `WealthWatchItem`, `WealthBucketBreakdown`, `WealthHoldingWarning`, `WealthPaydayItem`, `WealthPaydayPlan`, `WealthBriefingNewsItem`, `WealthBriefingActionItem`, `WealthBriefing`, `WealthDecision`, `WealthDashboard`。

- [ ] **Step 3: 在 `lib/data/wo_api.dart` 新增全部 Wealth API 方法**

覆盖 `wealthDashboard`、`wealthConfig`、`updateWealthConfig`、`wealthHoldings`、`createWealthHolding`、`updateWealthHolding`、`deleteWealthHolding`、`scanWealthHoldings`（multipart 多图上传）、`batchUpsertWealthHoldings`、`wealthWatchlist`、`createWealthWatchItem`、`updateWealthWatchItem`、`deleteWealthWatchItem`、`refreshWealthWatchlist`、`wealthBriefings`、`generateWealthBriefing`、`deleteWealthBriefing`、`wealthDecisions`、`createWealthDecision`、`deleteWealthDecision`。

- [ ] **Step 4: 提交**

```bash
git add lib/theme/wo_tokens.dart lib/theme/color_token.dart lib/widgets/wo_cinema.dart lib/data/models.dart lib/data/wo_api.dart lib/features/plugins/plugin_pages.dart
git commit -m "feat(wealth): wire Flutter theme token, models, API client and plugin registry"
```

---

### Task 8: Flutter 家庭理财主壳、总览仪表盘与可自定义配置页

**Files:**
- Create: `lib/features/plugins/wealth/wealth_common.dart`
- Create: `lib/features/plugins/wealth/wealth_page.dart`
- Create: `lib/features/plugins/wealth/wealth_overview_view.dart`
- Create: `lib/features/plugins/wealth/wealth_config_page.dart`

- [ ] **Step 1: 实现 `wealth_common.dart` 与 `wealth_page.dart`**

- `wealth_common.dart`：金额（支持 `万` / `¥` 清晰格式化）、盈亏红涨绿跌（中国 A 股习惯：正收益暖红，负收益青绿）、五档信号色块与中文标签、渠道/份额/资产桶中文名称。
- `wealth_page.dart`：4 Tab（`总览` / `持仓` / `估值信号` / `研报日志`）+ 右上角设置按钮跳转 `WealthConfigPage` + `ValueNotifier<int> _tick` 跨 Tab 静默联动刷新（严格不闪屏）。

- [ ] **Step 2: 实现 `wealth_overview_view.dart`**

展示 5 张卡片（全部遵循 `WoCard` 与静默刷新规范）：
1. **核心净值与盈亏总览卡**：核心投资池总市值、总盈亏与收益率，以及独立标注的旧仓过渡区、独立个股仓。
2. **家庭安全垫水位卡**：自动联动 `记账` 月均开支算出 `20w + 6个月开支`，直观进度条（已满绿标 / 缺口橙标）。
3. **5 大类目标 vs 实际配比卡**：每一类双条/进度展示目标占比 vs 当前穿透占比、偏离度徽章（超 ±5% 亮再平衡提醒），右上角直达配置修改。
4. **本月发薪日行动卡**：联动 `退休倒计时` 月结余，直接给出每一大类本月建议投入金额与理由。
5. **最新 AI 理财简报卡片**：展示市场温度、标题、一句话核心摘要与生成模型标记（如 `Gemini 4 Neon`），点击跳到研报详情。

- [ ] **Step 3: 实现 `wealth_config_page.dart`**

支持用户在 App 端自由编辑：
- **核心大类目标比例**：每个大类可调百分比（步进/数字输入）、实时显示合计百分比（非 100% 时高亮提示并禁用保存），支持新增/删除自定义大类（如自行决定是否给恒生科技留 5% 档位）；
- **安全垫与定投参数**：应急资金目标金额、生活费预留月数、月结余投入比例、再平衡偏离提醒阈值、QDII 溢价率红线；
- **五档估值分位阈值**：深绿/浅绿/黄/橙分界点与 ERP 高性价比分界点。

- [ ] **Step 4: 提交**

```bash
git add lib/features/plugins/wealth/wealth_common.dart lib/features/plugins/wealth/wealth_page.dart lib/features/plugins/wealth/wealth_overview_view.dart lib/features/plugins/wealth/wealth_config_page.dart
git commit -m "feat(wealth): add Flutter overview dashboard and editable allocation config page"
```

---

### Task 9: Flutter 穿透持仓页、编辑页与截图批量识别确认页

**Files:**
- Create: `lib/features/plugins/wealth/wealth_holdings_view.dart`
- Create: `lib/features/plugins/wealth/wealth_holding_edit_page.dart`
- Create: `lib/features/plugins/wealth/wealth_scan_review_page.dart`

- [ ] **Step 1: 实现 `wealth_holdings_view.dart`**

- 顶部如有风险提示（多头重复持有 / C 类份额费率 / 旧仓仍开定投），显示折叠提示横幅；
- 持仓按 **核心大类穿透分组** 展示小计市值与占比，底部独立分区展示 **「旧仓过渡清理区」** 与 **「独立个股隔离仓」**；
- 卡片展示渠道标签（场内/支付宝/银行）、份额类型标签（ETF/联接A/联接C）、市值与红涨绿跌盈亏，以及更新人 `MemberAvatar`；
- 底部双入口（或底部操作栏）：`📷 截图批量导入`（调用 `pickAndCompressMultiImage(max: 6)` 上传识别）与 `+ 手动记一笔`；增删改全走 `_refreshSilently()` 不闪屏。

- [ ] **Step 2: 实现 `wealth_holding_edit_page.dart`**

支持新建/编辑单条持仓：名称、代码、渠道、份额类型、所属资产大类（动态读取家庭配置大类 + 旧仓过渡区 + 独立个股隔离仓）、归属标签（如家庭主账户/老公个股）、市值、盈亏（自动推导本金）、份额/成本/现价、退出计划备注、是否在定投开关。

- [ ] **Step 3: 实现 `wealth_scan_review_page.dart`**

展示截图批量识别结果草稿列表：
- 每条显示勾选框、识别到的名称/代码/渠道/市值/盈亏/推荐归属桶；
- 若匹配到已有持仓，清晰标注 **`将更新已有持仓（旧 ¥15,092 → 新 ¥15,800）`**；否则标注 **`新增持仓`**；
- 支持逐条点开修改分类或金额，底部「确认导入已勾选（N 条）」一键调用 `batchUpsertWealthHoldings` 落库并返回静默刷新。

- [ ] **Step 4: 提交**

```bash
git add lib/features/plugins/wealth/wealth_holdings_view.dart lib/features/plugins/wealth/wealth_holding_edit_page.dart lib/features/plugins/wealth/wealth_scan_review_page.dart
git commit -m "feat(wealth): add penetrated holdings view, editor and screenshot batch scan review"
```

---

### Task 10: Flutter 估值信号页、AI 研报与决策日志页 + 版本日志收尾

**Files:**
- Create: `lib/features/plugins/wealth/wealth_signals_view.dart`
- Create: `lib/features/plugins/wealth/wealth_briefings_view.dart`
- Modify: `CHANGELOG.md`
- Modify: `pubspec.yaml`

- [ ] **Step 1: 实现 `wealth_signals_view.dart`**

- 顶部栏带「立即刷新行情」按钮（调用 `refreshWealthWatchlist` 后静默刷新）与 `+ 添加标的`；
- 按大类展示关注清单：名称、代码、最新价/涨跌幅、**五档红绿灯徽章 + 建议定投倍率**、PE/PB 10 年分位、ERP 股债性价比、250 日均线偏离度、以及海外宽基专属的 **QDII 溢价率（超红线标红警告）**；
- 点击单条可编辑指数估值分位（便于手动补充或微调）或删除。

- [ ] **Step 2: 实现 `wealth_briefings_view.dart`**

- 顶部支持切换「AI 研报」与「决策日志」子分段，右上角提供「家庭 AI 即时生成」备用按钮与「记一笔决策」按钮；
- 研报卡片显示期数、市场温度徽章、标题、摘要、来源标签（`Gemini 4 Neon · Antigravity` 或 `家庭 AI`），点击进入详情页查看：4 类核心新闻摘要、可执行行动清单（每条行动可一键点击「按此记决策」自动预填决策表单）、旧仓退出跟踪与风险提醒、完整 Markdown 正文；
- 决策日志时间线展示每笔操作类型、标的、金额、当时估值信号、决策理由与记录人真实头像（`MemberAvatar`）。

- [ ] **Step 3: 更新 `CHANGELOG.md` 与 `pubspec.yaml`**

按 `AGENTS.md` 规范，将 `pubspec.yaml` 递增为 `2.2.0+58` 并在 `CHANGELOG.md` 顶部新建 `## 2.2.0+58` 条目：
`- 新增「家庭理财」插件，支持自定义资产配置、持仓穿透与截图批量识别、宽基估值红绿灯及 AI 宏观研报`

- [ ] **Step 4: 最终检查与提交**

```bash
git add lib/features/plugins/wealth/wealth_signals_view.dart lib/features/plugins/wealth/wealth_briefings_view.dart CHANGELOG.md pubspec.yaml
git commit -m "feat(wealth): add valuation signals, AI briefings, decision log and changelog"
```

- 在具备 `uv` 与 `flutter` 的环境中运行全量回归：
  - `cd backend && uv run ruff check . && uv run pytest`
  - `flutter analyze && flutter test`
  - *(注：不执行 `backend/deploy/release.sh` 线上发版，等待用户验收确认后再发版。)*
