# 小程序纪念日迁移验证

日期：2026-10-30。

## 当前状态

纪念日是本轮第一个插件。代码、自动化验证、模拟器视觉检查、真实微信送达和点击跳转验证已完成。后端已部署，正式 AppID 域名配置刷新后可正常登录，用户于 2026-10-30 确认「测试了，可以收到」及「跳转正常」。自动化另已覆盖登录后和切换家庭的消息跳转。

- 独立分包：`miniprogram/package-anniversary/`，复用家庭纪念日 CRUD。
- 支持按服务端倒数排序、公历 / 农历周年、emoji、备注、新增、编辑、确认删除和提前 0 / 1 / 3 / 7 天提醒。
- 已有列表静默刷新，失败保留旧数据；请求固定会话和家庭，离开、换号、切家庭后丢弃迟到响应。
- 修复 2 月 29 日纪念日跨年计算失败，平年使用 2 月最后一天；App 与微信统一按北京时间计算日期。

## 已确认的微信差异

用户确认该账号没有长期模板，选择先接入微信一次性订阅再迁移提醒插件，并提供以下模板：

| 项目 | 配置 |
| --- | --- |
| 标题 / 编号 | 项目进展提醒 / 1675 |
| 模板 ID | `YUJwnvX36_i0cO8MO9S_rtL8G51_bTkvEVl_S_AT4Qw` |
| `date5` 开始时间 | 本次周年对应的公历日期，包含农历周年换算 |
| `thing7` 备注 | 纪念日名字与倒数，清除换行并限制到 20 字符 |
| 适用场景 | 纪念日插件的开始时间提醒 |

各成员只能为自己订阅；一次授权绑定本人、家庭、纪念日和一次周年，不能挪给其他提醒。App 原有家庭提醒继续运行。小程序不展示无法可靠获取的「剩余授权次数」，最终发送权限由微信判定。

## 服务端与接口

根路径：`/api/v1/families/{family_id}/plugins/anniversary`。

| 方法 / 路径 | 作用 |
| --- | --- |
| `GET /wechat-subscriptions` | 本人的微信提醒配置、各纪念日本次周年和登记状态；不返回 openid 或密钥 |
| `POST /dates/{id}/wechat-subscription` | 原生授权返回 accept 后登记 `request_id`、`template_id`、`occurrence_date`；要求有效小程序会话、微信绑定及家庭成员身份 |
| `DELETE /dates/{id}/wechat-subscription` | 取消本人该纪念日待发送提醒，不改变其他成员 |

迁移 `a6b7c8d9e0f1` 新增 `wechat_anniversary_subscriptions`，同时保存授权意向与发送队列。登记幂等；重复登记已发送 / 已取消的原请求不会重新激活。发送前持久化 `sending`，并重新检查绑定、注销状态、成员身份、提醒开关、当前周年和通知偏好。解绑 / 注销清除授权快照。

微信明确返回未订阅 `43101` 时要求重新授权。明确拒绝且可重试的错误最多尝试 3 次。发送超时、响应无法解析或发送 worker 崩溃后状态不明时标记 `uncertain`，不自动重发，避免重复消费授权。仅最新的一次有效登记可以发送。

官方参考：[客户端订阅接口](https://developers.weixin.qq.com/miniprogram/dev/api/open-api/subscribe-message/wx.requestSubscribeMessage.html)、[发送订阅消息](https://developers.weixin.qq.com/miniprogram/dev/server/API/mp-message-management/subscribe-message/api_sendmessage)、[稳定版 access_token](https://developers.weixin.qq.com/miniprogram/dev/server/API/mp-access-token/api_getstableaccesstoken.html)。

## 已执行验证

| 验证 | 结果与范围 |
| --- | --- |
| `node --test miniprogram/tests/*.test.js` | 121 项通过，真实页面模块与请求层配合微信 SDK 替身，覆盖 CRUD、刷新、授权拒绝 / 关闭、登记断网重试、取消和登录后消息跳转 |
| 后端纪念日、微信授权、通知偏好、注销及新订阅测试 | 98 项通过，本地 ASGI 与 PostgreSQL，微信服务使用 httpx MockTransport 或模拟发送器，未向真实用户发送消息 |
| 独立提取暂存内容验证 | 小程序新增 28 项、后端相关 94 项通过，确认本项不依赖工作区其他未提交改动 |
| 线上代码叠加部署验证 | 从线上代码快照叠加本插件改动，98 项后端测试通过，保留线上已有账号修复 |
| Ruff 与 `git diff --check` | 通过 |
| 官方 `wcc` / `wcsc` 编译 | 新页面及样式通过 |
| 微信开发者工具 2.02.2609240 / 基础库 3.17.5 | 实际加载新分包，检查空态、表单和订阅状态 |
| iPhone 16，393 × 852 | 列表、待订阅 / 已订阅、取消入口均可读，按钮无溢出 |
| HUAWEI Mate X6 外屏，346 × 781 | 长标题省略不挤倒数，订阅按钮、提醒说明与四个提前天数选项无横向溢出；表单可纵向滚动 |

早期视觉样例只注入页面内存。部署前也检查了新接口返回 404 时保留纪念日列表和可重试提示的降级行为。部署后另由用户在真实微信完成订阅和收件测试，不将模拟器视觉样例当作送达证据。

## 部署与真机验收

部署前运行数据库迁移，再启动新代码。复用服务端已有的 `WECHAT_APP_ID` / `WECHAT_APP_SECRET`，不要把 Secret 或 access_token 放到小程序。

```dotenv
WECHAT_SUBSCRIBE_ENABLED=true
WECHAT_ANNIVERSARY_TEMPLATE_ID=YUJwnvX36_i0cO8MO9S_rtL8G51_bTkvEVl_S_AT4Qw
WECHAT_SUBSCRIBE_STATE=developer
WECHAT_SUBSCRIBE_POLL_SECONDS=60
```

`WECHAT_SUBSCRIBE_STATE` 根据预览版本选 `developer` / `trial`，上线改为 `formal`。模板属于正式 AppID。通过独立验收目录重新导入后，开发者工具已确认使用 `wx9e272cd4e3413966`。服务器获取稳定版 token 如遇 `40164`，需在公众平台配置服务器 IP 白名单。

已由用户授权完成后端部署：

- 线上先备份代码与配置，再在现有代码上叠加本次改动，未覆盖已部署的账号修复。
- 数据库迁移至 `a6b7c8d9e0f1`，`wo-backend` 重启后为 active。
- 业务域名 HTTPS 下 `/api/v1/health` 与 `/api/v1/health/db` 均正常，数据库已连接。
- 稳定版 token 获取成功；开启订阅发送、采用 `developer` 跳转环境及 60 秒轮询。
- 已上传 183 KB 预览包并保存二维码。用户补充正式 AppID 合法域名后，在开发者工具「详情 → 项目配置 → 域名信息」刷新，确认 request / uploadFile / downloadFile 均包含 `https://wo.chunyi-work.online`，重新编译后可登录家庭首页。
- 用户确认真实微信可以收到测试提醒；后台仅有 1 条 `sent`，尝试次数为 1、错误码为空。核验时未打印 openid、token 或其他凭据。

1. 使用正式 AppID 的开发版或体验版，以本人测试账号登录并绑定微信。
2. 新建今天的测试纪念日，开启当天提醒并保存；点「订阅本次微信提醒」，本人在微信弹窗同意。
3. 确认页面显示已订阅，等待一个轮询周期，核对服务通知的日期和备注；再次轮询不重复发送。
4. 点击消息，分别验证已登录、冷启动和当前选择了其他家庭的情况，均应回到有权限的正确家庭纪念日。
5. 拒绝授权时不登记；关闭微信订阅总开关时有明确提示；授权后登记断网可重试且不重复授权。
6. 用第二个自有测试账号验证各成员分别订阅与取消；不要把一个人的授权当作通知全家的权限。

真实微信授权、送达及消息点击已验证；第二账号与各类真机异常场景仍可按上述步骤补充验收，对应自动化已通过。后端已部署、小程序已上传预览，尚未提审或发布小程序。

## 既有工作区改动

开始时回忆、记账、账号与插件目录已有未提交改动，均予以保留。初始共享文件快照存于 `/tmp/wo-plugin-migration-baseline/`。

本项提交只包含纪念日和其微信订阅所需内容。既有未跟踪的 `miniprogram/tests/plugins.test.js` 将「不支持插件」样例 ID 从 `anniversary` 改为 `unmigrated`，保持原测试意图；该文件其余原有内容不应混入纪念日 commit。
