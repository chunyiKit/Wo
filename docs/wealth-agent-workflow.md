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
