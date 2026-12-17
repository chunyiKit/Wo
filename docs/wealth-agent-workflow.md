# 家庭理财 Antigravity（Gemini 4 Neon）研报同步 SOP

本文档用于配合 Mac 端的 Antigravity（手动对话触发或 `/schedule` 定时任务），**零额外 API 费用、无需国内服务器代理**地完成「抓取硬指标 → 宏观新闻去噪研判 → 推送研报至云端并通知手机 App」全闭环。

## 1. 服务器一次性配置

在云端服务器 `/etc/wo/app.env` 中补充：

```bash
# 开启每日行情估值同步与低估/溢价预警
WEALTH_SYNC_ENABLED=true
# 用 openssl rand -hex 24 生成一串随机密钥
WEALTH_AGENT_TOKEN=<随机密钥>
```

保存后重启后端：`sudo systemctl restart wo-backend`。

## 2. 本机 Mac 环境变量

将以下 3 个变量配置在本地私密文件（勿提交 Git）：

```bash
export WO_WEALTH_BASE_URL="https://你的域名或IP"
export WO_WEALTH_FAMILY_ID="<家庭 UUID>"
export WO_WEALTH_AGENT_TOKEN="<与服务器一致的密钥>"
# 若用自签证书再加一行：
# export WO_CA_CERT="/Users/luochunyi/Wo/assets/certs/wo_ca.crt"
```

## 3. 每次研报执行的固定 4 步

### Step 1：拉取脱敏持仓与指标快照

```bash
python3 tool/wealth_agent_sync.py pull-snapshot -o /tmp/wealth_snapshot.json
```

### Step 2：固定检索 4 类高信噪比新闻（严禁纳入盘中小作文/个股谣言）

1. **中国宏观政策与核心硬数据**：央行货币政策（降准/降息/LPR/社融）、重要会议财政定调、资本市场分红回购与长线资金入市动态、PMI/CPI/社零/进出口数据。
2. **全球流动性与外部变量**：美联储利率路径与点阵图、美通胀与非农、10 年期美债收益率、美元与人民币汇率、重大经贸/关税/地缘节点。
3. **市场资金面与宽基估值**：宽基 ETF 申赎流向、南北向资金、沪深300/中证A500/红利低波/标普500 最新 10 年 PE/PB 分位及 10 年期国债收益率。
4. **旧仓过渡标的周期动态**：仅跟踪仍未退出的旧行业/过渡仓（如电力/有色/军工/恒生科技）的基本面修复与退出窗口。

### Step 3：（可选）同步最新 10 年历史估值分位

将最新查得的 10 年 PE/PB/ERP 分位写入 `/tmp/wealth_metrics.json` 后推送：

```bash
python3 tool/wealth_agent_sync.py push-metrics --file /tmp/wealth_metrics.json
```

### Step 4：生成结构化简报 JSON 并推送到云端 App

输出 JSON 格式严格遵循后端 `WealthBriefingCreate`：

```json
{
  "period_label": "2026-W51",
  "title": "不超过28字的本期核心结论标题",
  "market_temperature": "light_green",
  "summary": "100-150字核心摘要，清晰说明当前市场温度、发薪日结余优先投向与风控要点。",
  "news_highlights": [
    {
      "category": "国内宏观政策",
      "headline": "新闻要点",
      "impact": "对家庭宽基/债券/黄金的实际定价影响",
      "source": "信息来源"
    }
  ],
  "action_items": [
    {
      "bucket": "cn_broad",
      "action": "发薪日分批建仓",
      "amount_hint": "¥20,000",
      "reason": "当前低配且估值处于低估区",
      "priority": "high"
    }
  ],
  "legacy_exit_notes": "对旧行业 ETF 与恒生科技 C 的纪律跟踪（停补、按窗口分批退出）",
  "risk_warnings": ["若标普500场内溢价超过2.5%严禁追买"],
  "raw_markdown": "完整 Markdown 深度复盘内容...",
  "model_name": "Gemini 4 Neon",
  "source": "antigravity_agent",
  "notify": true
}
```

执行推送（成功后云端会自动写入数据库并通过极光推送提醒手机）：

```bash
python3 tool/wealth_agent_sync.py push-briefing --file /tmp/wealth_briefing.json
```

---

## 4. 家庭 5~10 年穿越牛熊 · 慢投资宪法（每次研报与建议必须遵守）

> 适用画像：接触投资不到一年、以 **5~10 年长期复利** 为目标的工薪双职工家庭。一切建议以「睡得着觉、拿得住、熬过完整牛熊」为第一原则。

1. **现金流口径**：家庭真实月度可投资结余按 **¥40,000/月** 测算（App 配置中 `monthly_invest_ratio` 建议配合设为 92%，留足生活缓冲）；6 个月生活费 + ¥20 万应急备用金始终独立留存。
2. **第一年温和慢建节奏（严禁激进一把梭）**：
   - **A 股核心宽基（首选 中证A500 `512050`，与现有 30% 红利低波天然互补）**：首次试水底仓 **¥5,000 ~ ¥8,000**，后续按月定投 **¥6,000 ~ ¥8,000**；若估值跌入深绿区（PE 10Y 分位 < 15% 或 ERP 分位 > 85%），最多提高至 1.5 倍节奏。
   - **黄金对冲（华安黄金 ETF `518880`）**：每次补仓 **¥2,000 ~ ¥3,000**，每月节奏 **¥2,000 ~ ¥2,500**，逐步摊平成本并向 10% 目标靠拢。
   - **单月权益 + 黄金总投入封顶**：**≤ ¥15,000/月**（第一年磨合期），存量约 40 万待投“子弹”有意识拉长至 **24~36 个月** 分批入场，其余闲置资金先放在 **短债/货币/国债逆回购等稳健固收底仓** 吃利息。
   - **QDII 溢价红线**：标普500 (`513500`) / 纳指100 (`513100`) 场内溢价率 > `2.5%` 时严禁场内买入，改由场外限额慢定投或等待溢价回落。
3. **基本面优先的止盈与止损铁律**：
   - **绝不因单纯价格波动触发宽基/黄金的恐慌割肉**：只有当 `fundamental_status == "deteriorating"`（基本面确认走弱/逻辑证伪）**且**跌破止损线时，才给出止损减仓建议；若基本面仍为 `healthy`（稳健）或 `watch`（观察），跌破风控线仅触发「基本面体检提醒」，避免卖在周期底部。
   - **止盈看估值 + 盈利 + 仓位三合一**：优先以估值红灯（PE 10Y 分位 > 75%）和仓位超配偏离度（> 5%）驱动分批止盈；盈利触及目标止盈线但估值仍健康时，默认建议「继续持有或仅微调落袋」。
   - **默认风控阈值**：
     - 红利低波 / 自由现金流 (`dividend_fcf`)：止盈 `+20%` / 风控 `-10%`
     - A 股宽基 (`cn_broad`) & 海外宽基 (`overseas_broad`)：止盈 `+30%` / 风控 `-15%`
     - 黄金 (`gold`)：止盈 `+25%` / 风控 `-15%`
     - 自主科技卫星仓 (`custom_*`)：止盈 `+30%` / 止损 `-20%`
     - 旧行业过渡仓 (`legacy_exit`)：止损复查 `-20%`（严禁加仓摊平，优先等反弹窗口分批退出）

---

## 5. 对话同步交易 & 基本面维护 SOP

### 5.1 聊天报单 → 一键入账 + 自动记日志

当用户在对话中告知某笔真实执行（例如“我今天买了 6000 元 512050，成交价 1.032”或“按你建议加了 2500 元黄金”），Antigravity 执行：

```bash
python3 tool/wealth_agent_sync.py record-trade --file /tmp/wealth_trade.json
```

JSON 结构（对应后端 `AgentTradeRequest`）：

```json
{
  "action_type": "dca",
  "name": "中证A500ETF华夏",
  "code": "512050",
  "channel": "broker",
  "share_class": "etf",
  "bucket": "cn_broad",
  "owner_label": "mine",
  "amount": "6000.00",
  "price": "1.0320",
  "rationale": "执行 2026-W51 温和慢建计划：中证A500 首笔试水底仓，估值处于10年低位区",
  "fundamental_status": "healthy",
  "fundamental_note": "覆盖A股500家行业龙头，与红利低波互补，长期基本面稳健",
  "notify": true
}
```

后端会在**同一事务内**：
1. 自动匹配已有持仓（加权更新份额、均价、总成本与最新市值）或自动新建持仓并写入默认止盈/止损线；
2. 写入一条带当前估值信号快照与关联研报的 `wealth_decisions` 决策日志；
3. 向手机端推送「已录入交易」确认通知。

### 5.2 每次周报同步更新基本面评级

每次推送研报时，顺手调用 `push-fundamentals` 刷新各持仓的 `fundamental_status`（`healthy` / `watch` / `deteriorating`）与简明依据，让 App 每日自动盯盘时“看清基本面再提醒止盈/止损”：

```bash
python3 tool/wealth_agent_sync.py push-fundamentals --file /tmp/wealth_fundamentals.json
```

### 5.3 定向修正持仓数据

```bash
python3 tool/wealth_agent_sync.py fix-holdings --file /tmp/wealth_fix.json
```
