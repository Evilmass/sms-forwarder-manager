# SMS Cluster Manager — 多设备短信接收保号平台

SMS Cluster Manager 面向多设备短信接收、定时保号和远程运维。不同型号的短信设备通过 MQTT 统一接入，管理端由 FastAPI、SQLite、Vue 3 和 Element Plus 组成。

配套的合宙 Air8000 设备端固件脚本见 [air8000-sms-forwarder](https://github.com/Evilmass/air8000-sms-forwarder)；管理端同样支持任意遵循下文 MQTT 契约的其他型号设备接入。

## 核心功能

| 页面 | 主要能力 |
|---|---|
| 仪表盘 | 设备、短信、命令三项统计，以及最近短信列表 |
| 设备管理 | 型号、别名、SIM、号码、运营商、网络、信号、在线状态、手动重启、定时重启 |
| SIM 档案 | 按 ICCID 保存卡片名称、号码、最近位置与保号成功时间，支持临时优先收信 |
| 短信记录 | 收发记录查询、多条件筛选和 UTF-8 CSV 导出 |
| 定时短信 | 管理端/设备端双执行模式、目标卡核对、有限补偿、截止提醒、异常核查与任务迁移 |
| 通知渠道 | 全局或设备专属渠道（飞书、钉钉、企业微信、Telegram、Bark、Gotify、VoceChat、SMTP），按事件订阅 |
| 命令中心 | 短信发送、SIM 切换、设备信息、状态上报、短信轮询间隔调整、通知测试、设备重启 |

- **连接状态与界面**：页面顶部导航栏通过 `/health` 轮询实时显示“MQTT 已连接/离线”；仪表盘统计卡片聚焦于设备、短信和命令三项指标。管理端采用浅色青绿主题并适配桌面与移动端，设备高级信息、短信全文和命令原始回执在详情抽屉查看，选中多台设备后显示批量控制。界面截图与交互测试说明见 [docs/ui-optimization.md](docs/ui-optimization.md)。
- **网页新短信提醒**：登录后每 5 秒检查新收件，通过站内弹窗、头部角标和浏览器标签页标题提示未查看数量；点击提醒进入短信首页加载完成后自动清除提醒，退出登录时清理状态。
- **手动重启与定时重启**：可在设备页「更多 → 重启设备」（或命令中心）下发 `reboot` 并跟踪回执；也可在设备页「更多 → 定时重启」配置启停、北京时间与执行星期。定时重启计划由设备持久化并在本地执行，断网仍有效，开机自动跳过错过的时间，发信或切卡忙碌时最多延后 5 分钟。

## 项目结构

```text
backend/             FastAPI、SQLite、常驻 MQTT 客户端与后端测试
frontend/            Vue 3 + Element Plus 单页管理端与前端测试
docker-compose.yml   EMQX、后端和前端的 Docker Compose 编排
.env.example         环境变量与部署配置示例
update-docker.sh     Linux / 群晖一键拉取并滚动更新脚本
SECURITY.md          安全披露流程与生产部署安全清单
dev.md               本地开发与联调指南
dataflow.md          业务数据流与架构说明
docs/                核心能力、可靠性与界面测试文档
```

所有数据库时间统一为 Asia/Shanghai（UTC+8）。后端密钥、密码和 token 仅从环境变量读取。延伸文档：

- 安全披露与生产加固清单：[SECURITY.md](SECURITY.md)
- 核心能力与交互契约：[docs/core-features.md](docs/core-features.md)
- 可靠投递、数据库升级与备份恢复：[docs/reliability.md](docs/reliability.md)
- 界面说明与浏览器测试：[docs/ui-optimization.md](docs/ui-optimization.md)

## Docker 部署

### 首次部署

1. 复制环境变量模板 `.env.example` 为 `.env`，并替换为强随机密钥、密码与 bcrypt 登录密码哈希（生成命令见 `.env.example` 注释）：

   ```bash
   cp .env.example .env
   ```

2. 创建 Compose 挂载所需的宿主机目录（部分平台的 Docker 不会自动创建缺失的绑定目录）：

   ```bash
   mkdir -p data/emqx/data data/emqx/log logs emqx-certs
   ```

3. 准备 EMQX 的 MQTTS（TLS）证书。`docker-compose.yml` 默认开启 `8883` MQTTS 监听器，启动前必须在 `./emqx-certs/` 下准备 `fullchain.pem`（完整证书链）与 `privkey.pem`（私钥），否则 EMQX 会因缺少证书文件而启动失败：

   - **方式 A（公网生产推荐：申请 Let's Encrypt 免费证书）**

     如果已有指向本机的域名（例如 `mqtt.example.com`），可使用 Certbot 或 acme.sh 申请证书（独立模式需临时放行 80 端口，或改用 DNS 验证）：

     ```bash
     # 示例：使用 certbot 申请证书
     sudo certbot certonly --standalone -d mqtt.example.com

     # 复制实体文件到 emqx-certs（注意使用 -L 解引用软链接，容器内无法访问宿主机 /etc/letsencrypt）
     sudo cp -L /etc/letsencrypt/live/mqtt.example.com/fullchain.pem emqx-certs/fullchain.pem
     sudo cp -L /etc/letsencrypt/live/mqtt.example.com/privkey.pem emqx-certs/privkey.pem
     ```

     证书通常 90 天过期，建议在 Certbot/acme.sh 的续期钩子（deploy hook）中自动重新复制上述两份文件、执行下面的 `chown`/`chmod`，并重启 EMQX 容器使新证书生效。

   - **方式 B（纯内网测试 / 暂无域名：生成自签名证书）**

     ```bash
     openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
       -keyout emqx-certs/privkey.pem \
       -out emqx-certs/fullchain.pem \
       -subj "/CN=mqtt.local"
     ```

     使用自签名证书时，若设备端开启了服务端证书校验，需将 `fullchain.pem` 一并烧录到设备；公网环境建议使用方式 A 的受信任 CA 证书。

   - 如果你只在纯内网使用且不需要 MQTTS，也可以在 `docker-compose.yml` 中注释掉 `8883:8883` 端口映射、`EMQX_LISTENERS__SSL__DEFAULT__*` 环境变量和 `./emqx-certs` 挂载。

4. 设置挂载目录和证书文件权限。EMQX 与后端容器均以非 root 用户（UID 1000）运行，缺少权限会导致启动失败：

   ```bash
   chown -R 1000:1000 data logs emqx-certs
   chmod 644 emqx-certs/fullchain.pem
   chmod 600 emqx-certs/privkey.pem
   ```

5. 构建并启动服务：

   ```bash
   docker compose --env-file .env up -d --build
   ```

6. 在 EMQX Dashboard 创建 MQTT 用户（EMQX 默认禁止匿名连接并启用内置数据库认证，用户需手动创建）：

   - Dashboard 默认仅绑定宿主机 `127.0.0.1:28083`；如需局域网或 Tailscale 访问，可在 `.env` 中将 `EMQX_DASHBOARD_BIND` 设为对应内网 IP 或 `0.0.0.0` 并通过防火墙严格限制来源网段，然后通过 `http://<服务器IP>:28083` 打开（纯 HTTP）；
   - 使用 `.env` 中的 `EMQX_ADMIN_USERNAME` / `EMQX_ADMIN_PASSWORD` 登录；
   - 在「访问控制 → 认证 → 内置数据库 → 用户」中创建账号，凭据与后端 `.env` 的 `MQTT_USERNAME`/`MQTT_PASSWORD` 及设备端 `config.lua` 保持一致（建议为每台设备单独创建账号）；
   - 容器内 `backend` 通过 Docker 内网连接 `emqx:1883`（`.env.example` 默认值）；宿主机本地开发直连宿主机端口时改为 `127.0.0.1` 与 `2883`。

### 一键更新已部署的服务（Linux / 群晖）

根目录的 [update-docker.sh](update-docker.sh) 会拉取当前分支跟踪的远程分支，构建镜像并更新容器直至健康检查通过（需要 Bash、Git 和支持 `--wait` 的 Docker Compose v2）。请先将代码推送到远程仓库，再在服务器仓库目录执行：

```bash
bash update-docker.sh

# 仅更新前端，后端和 EMQX 保持运行
bash update-docker.sh --frontend-only
```

脚本会保留挂载的数据目录与日志，若检测到工作区存在未提交改动、分支分叉或构建失败会直接中止，不会执行清库或强制重置。需要定时更新时，可在群晖「任务计划」中添加用户定义脚本（提前配置免交互 Git 凭据）：

```bash
/bin/bash /volume1/docker/sms-forwarder-manager/update-docker.sh
```

脚本使用 Git 元数据目录内的 `update-docker.lock` 防止重叠执行；若被强制中断后遗留锁目录，确认无更新任务运行后用 `rmdir` 删除即可。脚本单测可运行 `python -B tests/test_update_docker.py`。

### 接入拓扑与端口说明

`docker-compose.yml` 中的 EMQX 宿主机端口映射如下：

- `0.0.0.0:8883 -> 8883`：公网 MQTTS（TLS）端口，推荐公网设备直接连接（若运营商封锁 8883，可在 `docker-compose.yml` 改为其他宿主机端口如 `28883:8883`）；
- `${EMQX_MQTT_BIND:-127.0.0.1}:2883 -> 1883`：明文 MQTT 端口，**默认仅绑定宿主机 `127.0.0.1`，不对公网开放**，供宿主机本地开发和 `cloudflared` 等本机隧道转发使用；如确需局域网/Tailscale 明文接入，可在 `.env` 修改 `EMQX_MQTT_BIND` 并用防火墙严格限制来源；
- `${EMQX_DASHBOARD_BIND:-127.0.0.1}:28083 -> 18083`：EMQX Dashboard，默认仅监听本机。

常见设备接入方式：

1. **MQTTS 直连（推荐）**：设备开启 `MQTT.tls = true`，连接 `<域名或公网IP>:8883`。
2. **Cloudflare Tunnel（TCP 转发）**：`mqtt.example.com:443 -> 宿主机 cloudflared -> 127.0.0.1:2883 -> EMQX 1883`（或转发至 `127.0.0.1:8883`）。注意 Cloudflare 对 TCP 服务不做 TLS 终结；且 LuatOS 设备 `mqtt` 库仅支持纯 MQTT/MQTTS，不支持 MQTT over WebSocket，不能走 Cloudflare HTTP/WebSocket 入口。

### 反向代理与登录防爆破说明

- 如果在管理端前端（`FRONTEND_PORT`）外层再套一层反向代理或隧道（如 Nginx、Caddy、Traefik、群晖反代、Cloudflare Tunnel），请确保外层代理正确追加 `X-Forwarded-For` 请求头，且外层代理的 IP 或网段包含在 `TRUSTED_PROXY_IPS` 中。
- 后端会仅在请求来自受信任代理时，自右向左解析 `X-Forwarded-For` 并跳过受信任代理跳（无 `X-Forwarded-For` 时回退到 `X-Real-IP`），既防止客户端伪造请求头，又避免所有访客共用外层代理 IP。
- Docker Compose 默认将 `TRUSTED_PROXY_IPS` 设为 loopback 与常见私网网段（`127.0.0.1,::1,172.16.0.0/12,10.0.0.0/8,192.168.0.0/16`）；如果局域网内存在不可信客户端，建议在 `.env` 中将其收窄为 Docker 容器网段与实际反代主机 IP。
- 登录限流默认 `LOGIN_MAX_ATTEMPTS=5`、`LOGIN_WINDOW_SECONDS=300`、`LOGIN_BLOCK_SECONDS=900`（15 分钟）。如果前端处于无法透传真实客户端 IP 的四层隧道或共享 NAT 之后，请保持较短的 `LOGIN_BLOCK_SECONDS`，避免异常尝试长时间误锁管理员。

## 本地开发

本地后端需要 Python 3.12 虚拟环境（推荐使用 `venv` 或 Conda）。直接运行依赖声明在 `pyproject.toml`，精确锁文件位于 `backend/requirements.txt`。

在项目根目录执行（以 PowerShell 为例，Linux/macOS 使用 `source .venv/bin/activate`）：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .dev.env
```

按本地环境填写 `.dev.env`（不要提交真实凭据，变量说明以 [.env.example](.env.example) 为准），然后启动后端：

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8008 --reload --env-file .dev.env
```

后端运行日志按 Asia/Shanghai 日期写入 `LOG_DIR/<年>/<月>-<日>.log`（默认为 `logs/`）。

启动前端：

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite 开发服务器会自动将 `/api` 和 `/health` 代理到本地后端；健康检查地址为 `http://127.0.0.1:8008/health`。更多联调说明见 [dev.md](dev.md)。

## 前端路由

管理端使用 Hash 路由，包含以下页面：

```text
#/login
#/dashboard
#/devices
#/sim-cards
#/sms
#/scheduled-sms
#/notifications
#/commands
```

## 后端 API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 数据库和 MQTT 健康状态 |
| POST | `/api/auth/login` | 登录并获取 JWT |
| GET | `/api/auth/verify` | 校验当前登录状态 |
| GET/PATCH/DELETE | `/api/devices`、`/api/devices/{device_id}` | 设备管理 |
| GET/PUT/POST | `/api/devices/{device_id}/reboot-schedule` | 设备定时重启配置与同步 |
| GET/PATCH | `/api/sim-cards`、`/api/sim-cards/{iccid}` | SIM 卡档案与优先收信 |
| GET | `/api/sms` | 短信记录查询与筛选 |
| GET | `/api/sms/updates` | 新收件游标与数量 |
| GET | `/api/commands`、`/api/commands/{command_id}` | 命令历史与异步执行结果 |
| POST | `/api/devices/{device_id}/commands` | 下发单设备命令 |
| POST | `/api/commands/batch` | 向多台设备批量下发命令 |
| CRUD | `/api/scheduled-sms` | 定时短信任务管理 |
| CRUD | `/api/notifications` | 通知渠道管理 |
| GET | `/api/data/export/sms` | 按当前筛选条件导出短信 UTF-8 CSV |

完整接口以 FastAPI OpenAPI 文档和 [backend/README.md](backend/README.md) 为准。

## MQTT 契约

| 方向 | 主题 | 用途 |
|---|---|---|
| 设备 → 后端 | `{device_model}/{device_id}/up/{event}` | 业务事件和关键错误上报 |
| 后端 → 设备 | `{device_model}/{device_id}/down/command` | 设备专属下行命令 |
| 设备 → 后端 | `{device_model}/{device_id}/status` | 在线/遗嘱状态（retain） |

`{device_model}` 为主题第一段（例如 `air8000`、`air724ug`、`esp32c3`）。后端自动从主题提取型号前缀并按对应前缀路由下行命令，新增设备型号无需修改后端代码。

设备关键错误通过 `device_error` 事件上报；设备在线/离线状态翻转时管理端会生成 `device_online` / `device_offline` 通知事件。

## 通知密钥与出站安全

- 通知渠道的新建默认值从 `.env` 中的 `NOTIFY_*` 变量读取；未配置时可在界面直接填写，也支持 `{ "env": "NOTIFY_*" }` 环境变量引用格式（受 `NOTIFY_*` 前缀隔离）。
- 新建通知渠道默认订阅全部业务事件（收到短信、发送短信、设备错误、设备上线/离线、定时任务失败）。保存时，token、密码、密钥和含凭据 URL 使用 `NOTIFICATION_ENCRYPTION_KEY`（Fernet）加密写入 SQLite；API 仅返回配置状态与掩码，修改渠道目标主机或地址时会清空旧密文要求重新输入。
- `COMMAND_TOKEN` 仅在发布 MQTT 消息的瞬间注入，不进入数据库记录、API 响应或日志。
- 通知出站请求仅允许 `http`/`https` 协议，SMTP 启用标准 TLS 证书与主机名校验，默认阻断回环、云元数据与私网地址；如确需访问局域网自建通知服务（如内网 Gotify / VoceChat），可在 `.env` 中显式设置 `NOTIFY_ALLOW_PRIVATE_URLS=true`。

## 短信导出

- 短信记录页支持按设备、时间范围、号码、运营商、状态和内容筛选并流式导出 UTF-8 CSV（`GET /api/data/export/sms`），每批读取 500 行并对公式前缀做安全转义。

## 验证

在仓库根目录已激活的 Python 3.12 虚拟环境中运行后端测试：

```powershell
python -B -m pytest -p no:cacheprovider backend\tests
```

在 `frontend/` 目录运行前端单元测试与生产构建：

```powershell
Set-Location frontend
npm.cmd test
npm run build
```

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
