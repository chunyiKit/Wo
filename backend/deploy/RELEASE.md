# 发布新版本 App（应用内更新）

面向运维：如何把一个新的 Android APK 推送给已安装用户。

后端只保存「一个最新 release」（APK + manifest），发布即覆盖上一个。App 在
「我的 → 关于「窝」→ 检查更新」里读取最新版本，按需下载并调起系统安装器。

---

## 本地连接配置

仓库只保存示例，实际后台地址存放在被 Git 忽略的本地文件中：

```bash
cp config/app.example.json config/app.local.json
cp backend/deploy/env/deploy.env.example backend/deploy/env/deploy.env
```

- `config/app.local.json`：填写 App 的 `WO_API_BASE_URL`，构建时通过
  `--dart-define-from-file` 注入。不要在这里放密钥。
- `backend/deploy/env/deploy.env`：填写 SSH 主机、API 地址、邀请链接根地址
  `WEB_BASE_URL` 和证书 SAN 所用的 `WO_SERVER_IP`。API 地址与 App 配置保持一致。
  这是可信的 shell 配置文件，部署、发布、版本查询和证书脚本会自动读取。
- 可用 `WO_APP_CONFIG_FILE` / `WO_DEPLOY_CONFIG_FILE` 指定其他配置文件的绝对路径。
  部署参数仍可通过对应环境变量覆盖；缺少必要配置会在执行操作前报错。
- `setup-server.sh` 在服务器上运行，需要在服务器的同目录准备部署配置，或用
  `WO_DEPLOY_CONFIG_FILE` 指定配置路径。新建 `/etc/wo/app.env` 时写入配置的
  `WEB_BASE_URL`；已有服务器仍以 `/etc/wo/app.env` 为准，不会自动覆盖。

本地部署配置不会通过 `deploy.sh` 的 rsync 上传。回环地址和监听地址属于本机
通信配置，保留在代码中。App 的连接目标仍可从安装包或网络连接获知；本次调整
避免把生产地址提交到仓库，不会清除已有 Git 历史中的地址。

## 一次性准备（每台服务器只做一次）

1. 在服务器生成发布密钥并写入 `/etc/wo/app.env`：

   ```bash
   openssl rand -hex 24          # 复制输出
   sudo nano /etc/wo/app.env     # 加一行 APP_RELEASE_TOKEN=<上一步的串>
   sudo systemctl restart wo-backend
   ```

   - 密钥为空时，发布接口 `POST /app/release` 返回 403（即发布被关闭）。
   - 这个密钥**不进代码库**，只在服务器和发布者手里。

2. 确认 nginx 已是仓库里的版本（`deploy.sh` 会自动安装）。`/api/v1/app/`
   放行了 200MB 上传与更长超时，APK 才能正常上传/下载。

3. （可选但强烈建议）在 `/etc/wo/app.env` 配 COS，把 APK 下行带宽从本机移到
   对象存储：

   ```
   COS_BUCKET=wo-app-1258101097
   COS_REGION=ap-shanghai
   COS_SECRET_ID=<CAM 子账号 SecretId>
   COS_SECRET_KEY=<CAM 子账号 SecretKey>
   ```

   - Bucket 设为「私有读写」。APK 上传也显式设置对象 ACL 为 `private`。
   - 密钥用 **CAM 子账号** 单独建一对，权限限定到该 bucket 及业务前缀，覆盖
     对象读取、写入、删除和 APK 分块上传；不能再仅授予 `cos:PutObject`，
     下载签名对应的账号必须具备 `cos:GetObject`。不要用主账号密钥。
   - `/app/version` 返回稳定的 `/api/v1/app/download?v=N`；实际下载时后端生成
     有效期 1 小时的签名链接并 302 跳转 COS，响应带 `Cache-Control: no-store`。
     APK 字节仍由 COS 直接传给客户端，后端只处理跳转。
   - 留空 = 新发布退化回本地盘 + `/app/download`（开发/测试默认即此）；
     已发布的 COS 版本仍需要有效的 COS 配置才能下载。
   - 配置变更后 `sudo systemctl restart wo-backend` 生效。下一次 `release.sh`
     发布即会把 APK 推到 COS。

   从公有读迁移到私有读写时：

   1. 先确认 CAM 读取权限并部署新版后端，验证 `/app/version` 返回后端下载入口，
      `/app/download` 返回带签名的 COS 跳转，且能够完整下载 APK。
   2. 再把桶设为私有读写，检查并移除 Bucket Policy、目录权限和对象 ACL 中的
      匿名读取授权；历史 APK 对象应继承私有桶权限或显式设为私有。
   3. 验证无签名的 APK URL 返回 403，重新访问下载入口仍能下载；同时抽查头像、
      回忆图片及图片直传。已打开的旧更新弹窗需重新检查更新以取得新入口。

   旧 `manifest.json` 中的 `cos_url` 会作为对象位置动态签名，无需重新发布 APK。
   临时签名不会写入 manifest。修改 `COS_APK_PREFIX` 不影响旧版本下载；若更换
   bucket 或 region，必须同步迁移对象和 manifest，否则下载接口返回 503。

4. （插件相关，按需）在 `/etc/wo/app.env` 配第三方服务密钥，留空则对应功能自动降级、
   不影响其它功能。完整清单见 `backend/deploy/env/app.env.example`：

   ```
   KIMI_API_KEY=<Moonshot Key>        # AI 能力（含植物日记看图分析，需 kimi-k2.6 多模态档）
   QWEATHER_API_KEY=<和风天气 Key>     # 植物日记按定位取当地天气；留空则仅看图分析
   ```

---

## 每次发布（推荐：一键脚本）

平时按这个流程，不用手敲版本号和参数：

1. 在 `pubspec.yaml` 递增 `version`（如 `0.2.0+2`，`+N` 必须递增）。
2. 在 [`CHANGELOG.md`](../../CHANGELOG.md) 顶部加一个同版本号的条目，列出本次更新（每条一句话）。
   每完成一个需求就往最新条目里加一行。
3. 用同一签名 key 构建：`bash tool/flutter.sh build apk --release`。
4. 发布：

   ```bash
   bash backend/deploy/release.sh            # 正式发布
   bash backend/deploy/release.sh --dry-run  # 先预览将发布的版本与说明
   ```

   `release.sh` 会从 `CHANGELOG.md` 顶部读版本与更新说明、校验与 `pubspec.yaml`
   一致、读取发布密钥（`/Users/chunyi/wo_release_token.txt`），再调用下面的
   `publish-apk.sh` 完成发布并回传状态。

下面是它底层用到的 `publish-apk.sh` 手动用法（需要单独指定版本/路径时用）。

## 每次发布（手动）

### 1. 递增版本号并构建

在 `pubspec.yaml` 把版本号往上调，**build number（`+N`）必须比上一版大**——
App 就是靠它判断「有没有新版」：

```yaml
version: 0.2.0+2     # 0.2.0 是展示版本名；+2 是 versionCode（必须递增）
```

然后用**同一个签名 key**构建 release APK（同包名 + 同签名才能覆盖安装、
保留登录态，不需要用户重新登录）：

```bash
bash tool/flutter.sh build apk --release
# 产物：build/app/outputs/flutter-apk/app-release.apk
```

### 2. 发布到服务器

```bash
WO_RELEASE_TOKEN=<服务器上的 APP_RELEASE_TOKEN> \
bash backend/deploy/publish-apk.sh \
    --apk build/app/outputs/flutter-apk/app-release.apk \
    --name 0.2.0 \
    --code 2 \
    --notes "新增应用内更新；修复若干问题"
```

成功时会打印新 release 的 JSON（含 size / sha256）。

### 3. 验证

```bash
bash backend/deploy/check-version.sh
```

`data.version_code` 应等于本次的 `--code`。然后在一台旧版本手机上进
「关于「窝」→ 检查更新」应能看到新版本。

---

## 参数说明

### publish-apk.sh 参数

| 参数 | 必填 | 说明 |
|------|------|------|
| `--apk`   | 是 | APK 文件路径 |
| `--name`  | 是 | 展示版本名，对应 pubspec 的 `x.y.z`，例如 `0.2.0`。仅用于展示 |
| `--code`  | 是 | versionCode，**必须等于** pubspec `+N` 里的 `N`，且大于线上当前值。App 据此比较 |
| `--notes` | 否 | 更新说明，展示在「关于」页。建议简短一句话 |

### 环境变量

| 变量 | 必填 | 默认 | 说明 |
|------|------|------|------|
| `WO_RELEASE_TOKEN` | 是 | — | 必须与服务器 `APP_RELEASE_TOKEN` 一致 |
| `WO_API_BASE_URL`  | 是 | 本地部署配置 | 后端地址，可用同名环境变量覆盖 |
| `WO_CA_CERT`       | 否 | — | 自签 CA 证书路径；不设则用 `curl -k` 跳过校验（仅发布通道，App 本身仍校验 CA） |

---

## 接口速查

| 方法 | 路径 | 鉴权 | 用途 |
|------|------|------|------|
| GET  | `/api/v1/app/version`  | 无 | 取最新版本元信息，未发布时 `data` 为 `null`。`download_url` 为 `/api/v1/app/download?v=N` |
| GET  | `/api/v1/app/download` | 无 | 本地模式：流式下载 APK；COS 模式：302 重定向到 COS（兼容旧版 App） |
| POST | `/api/v1/app/release`  | `X-Release-Token` | 发布/覆盖最新 release。配了 COS 时直接传到对象存储 |

---

## 常见问题

- **发布返回 403**：服务器没设 `APP_RELEASE_TOKEN`，或设了空值。
- **发布返回 401**：`WO_RELEASE_TOKEN` 与服务器不一致。
- **App 检查更新说「已是最新」但确实发了新包**：`--code` 没比线上大，或没比
  用户手机上的 build number 大。确认 pubspec 的 `+N` 已递增、`--code` 与之一致。
- **上传报 413**：APK 超过 200MB。调大后端 `APP_RELEASE_MAX_BYTES` 和 nginx
  `client_max_body_size` 后重启。
- **用户更新后要重新登录**：基本是因为换了签名 key 或包名导致被当成「全新安装」。
  务必用同一签名发布。
