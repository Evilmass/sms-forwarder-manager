# SMS Cluster Manager — 多设备短信接收保号平台

SMS Cluster Manager 面向多设备短信接收、定时保号和远程运维。不同型号设备通过 MQTT 统一接入，管理端由 FastAPI、SQLite、Vue 3 和 Element Plus 组成。

平台只保留与短信保号直接相关的能力。定位、WiFi/AP 配网、通用事件调试及其页面、API、命令和活动数据表均已移除。

## 当前功能

| 页面 | 主要能力 |
|---|---|
| 仪表盘 | 设备、短信、命令统计，以及最近短信 |
| 设备管理 | 型号、别名、SIM、号码、运营商、网络、信号、在线状态、重启设备、定时重启 |
| SIM 档案 | 按 ICCID 保存卡片名称、号码、最近位置和保号成功时间；临时优先收信 |
| 短信记录 | 收发记录查询、筛选和 CSV 导出 |
| 定时短信 | 双执行模式、目标卡核对、有限补偿、截止提醒、异常核查与任务迁移 |
| 通知渠道 | 全局或设备专属渠道、按业务事件订阅 |
| 命令中心 | 短信发送、SIM 切换、设备信息、状态、短信轮询、通知测试 |

头部始终通过 `/health` 轮询并显示“MQTT 已连接/离线”。MQTT 状态不占用仪表盘业务统计卡片。

## 界面与验收

管理端使用浅色青绿工作台；设备高级信息、短信全文和命令原始回执在详情抽屉查看。选中设备后显示批量控制，头部刷新更新当前页面，后台轮询保留现有内容。桌面与手机截图、双端功能分析和浏览器测试步骤见 [界面改造记录](docs/ui-optimization.md)。

## 明确不包含

- 定位采集、定位记录、地图或定位命令；
- WiFi/AP 设置、AP 启停和 AP 状态命令；
- 来电记录、话费/流量查询、RNDIS 控制及配置导入导出；
- 通用事件列表、事件注入、设备实时日志或长期设备日志表；
- 短信历史记录导入；
- Web 页面动态修改 MQTT/EMQX 运行参数。

设备固件已有的通信渠道和设备端通知能力不受管理端精简影响。

## 项目结构

```text
backend/             FastAPI、SQLite、常驻 MQTT 客户端、业务测试
frontend/            Vue 3 + Element Plus 单页管理端
docker-compose.yml   EMQX、后端和前端的部署编排
.env.example         环境变量及部署值的唯一示例
SECURITY.md          安全披露流程与生产部署安全清单
dev.md               本地开发与联调
dataflow.md          精简后的业务数据流
```

所有数据库时间统一为 Asia/Shanghai（UTC+8）。后端密钥、密码和 token 只从环境变量读取。安全披露与生产加固清单见 [SECURITY.md](SECURITY.md)。

可靠投递、定时任务版本同步、设备升级边界和 **schema v6/v7/v8/v9 → v10 备份恢复步骤**见 [实施与升级记录](docs/reliability.md)。升级保留业务数据，不通过清库重建完成。核心能力、启用方法与验收见 [核心能力记录](docs/core-features.md)。v6/v7 旧保号任务升级后先暂停核卡；v8 → v9 增加设备重启计划字段；v9 → v10 增加 `mqtt_dead_letters` 死信表。

设备页「更多 → 定时重启」（手机端为卡片按钮）可配置启停、北京时间和执行星期，全部星期即每天执行。更新 Air8000 脚本后等待设备确认，计划由设备持久化，断网仍执行。离线保存或关闭计划均需等待同步；未确认前旧计划继续执行。开机跳过错过的时间，正在发短信或切卡时最多延后 5 分钟。默认关闭，保存不会立即重启。

手动重启可从设备页「更多 → 重启设备」（手机端为卡片按钮），或命令中心选择设备后「更多操作 → 重启设备」执行；命令弹窗也可选择「重启设备」。确认后下发 `reboot` 并跟踪回执，设备确认命令后仍需等待重新上线；结果不确定时不会自动重发。设备页原有批量重启入口继续可用。

## 本地开发

本地后端需要 Python 3.12 虚拟环境（推荐使用 `python -m venv .venv`，也可使用 Conda 等虚拟环境）。默认开发和验证不使用 Docker。

直接运行依赖统一声明在 `pyproject.toml`；`backend/requirements.txt` 是由它生成并经过测试的精确依赖锁文件，更新命令见实施记录。

在项目根目录执行（以 PowerShell 为例，Linux/macOS 使用 `source .venv/bin/activate`）：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .dev.env
```

按本地环境填写 `.dev.env`。不要提交真实 MQTT 凭据、JWT、登录密码、命令 token 或通知密钥。部署端口和认证项以 [.env.example](.env.example) 为准，本文档不复制其具体值。

启动后端：

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8008 --reload --env-file .dev.env
```

后端运行日志按 Asia/Shanghai 日期写入 `logs/<年>/<月>-<日>.log`，例如
`logs/2026/07-22.log`。可通过根目录 `.dev.env` 中的 `LOG_DIR` 修改根目录；Docker
部署会把宿主机 `./logs` 挂载到后端容器。

启动前端：

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite 开发服务器会把 `/api` 和 `/health` 代理到本地后端。应用启动后可访问前端开发地址；后端健康检查为 `http://127.0.0.1:8008/health`。

## 部署与接入拓扑

### 首次部署

1. 部署仓库最新的 `docker-compose.yml`，并把 `.env.example` 复制为 `.env` 后填写。旧版 compose 文件引用 `EMQX_MQTT_BIND`/`EMQX_MQTT_PORT` 变量，会触发 `variable is not set` 警告且启动失败；新版已固定 2883 端口，不要保留旧文件。
2. 创建 compose 绑定的宿主机目录。Git 不跟踪空目录，Synology 等平台的 Docker 不会自动创建这些目录，缺失会导致 `Bind mount failed`：

   ```bash
   mkdir -p data/emqx/data data/emqx/log logs emqx-certs
   ```

3. EMQX 与后端容器均以非 root 用户（UID 1000）运行，挂载目录须归其所有，否则启动时报 `Permission denied`：

   ```bash
   chown -R 1000:1000 data logs emqx-certs
   chown 1000:1000 emqx-certs/*.pem
   ```

4. 构建并启动：

   ```bash
   docker compose --env-file .env up -d --build
   ```

5. 在 EMQX Dashboard 创建 MQTT 用户。compose 只配置了认证机制（禁止匿名、内置数据库），用户数据需要手动创建：

   - Dashboard 默认仅绑定宿主机 `127.0.0.1:28083`（安全默认）；如需局域网或 Tailscale 访问，可在 `.env` 将 `EMQX_DASHBOARD_BIND` 设为 `0.0.0.0` 并通过防火墙严格限制来源网段，然后通过 `http://<服务器IP>:28083` 打开（纯 HTTP，地址栏不要用 https）；
   - 用 `.env` 的 `EMQX_ADMIN_USERNAME`/`EMQX_ADMIN_PASSWORD` 登录（首次启动初始化）；
   - 「访问控制 → 认证 → 内置数据库 → 用户」中创建用户，凭据与后端 `.env` 的 `MQTT_USERNAME`/`MQTT_PASSWORD` 和设备端 `config.lua` 一致；建议每台设备单独建账号。
   - 容器内 `backend` 通过 Docker 内网连接 `emqx:1883`（`.env.example` 已默认配置 `MQTT_PORT=1883`）；宿主机本地开发直连宿主机映射端口时再改为 `127.0.0.1` 与 `2883`。

### 一键更新已部署的服务（Linux / 群晖）

根目录的 [`update-docker.sh`](update-docker.sh) 会拉取当前分支跟踪的远程分支，先构建镜像，再更新容器并等待健康检查。需要 Bash、Git、支持 `--wait` / `--wait-timeout` 的 Docker Compose v2，以及 Docker 操作权限。先将新代码推送到远程；服务器不会自动读取开发电脑上尚未推送的 commit。

在服务器仓库目录执行：

```bash
bash update-docker.sh

# 仅更新前端，后端和 EMQX 保持运行
bash update-docker.sh --frontend-only
```

脚本使用现有 `.env` 和 `docker-compose.yml`，默认构建前后端并更新全部 Compose 服务；EMQX 使用 compose 中固定的镜像版本。更新保留挂载的数据目录和日志，不执行 `down -v`、清库、强制重置代码或镜像清理。已跟踪文件有未提交修改、分支领先/分叉、拉取或构建失败时停止；未跟踪文件由 Git 自身的覆盖检查保护。构建失败不会更新容器；启动或健康检查失败可能已更新部分容器，应查看错误后重跑，不自动回退数据库。仅前端模式适用于不依赖后端变更的更新。

需要定时执行时，可在群晖「任务计划」中创建用户定义的脚本，选择有 Docker 权限的用户及运行时间，填写下面的命令（替换为实际仓库绝对路径）：

```bash
/bin/bash /volume1/docker/sms-forwarder-manager/update-docker.sh
```

Git 凭据需提前配置好，定时任务不能依赖交互输入密码。脚本使用 Git 元数据目录内的 `update-docker.lock` 目录防止任务重叠；若被强制终止后遗留锁，确认没有更新任务运行后再用 `rmdir` 删除该空目录。首次部署仍按上一节准备 `.env`、数据目录和 EMQX 用户；更新不会改写这些部署值。

脚本的更新与等待行为使用 [Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/) 和 [build](https://docs.docker.com/reference/cli/docker/compose/build/) 的标准选项。

脚本测试运行 `python -B tests/test_update_docker.py`，需要 Bash 和 Git（Bash 不在 PATH 时可设置 `BASH_EXECUTABLE`）。测试使用临时 Git 仓库和模拟 Docker 命令，覆盖代码更新、自更新、并发锁、失败停止、重试和数据保留，不连接实际 Docker 服务。

### 接入拓扑

EMQX 的宿主机端口映射固定写在 `docker-compose.yml`，不再使用 `EMQX_MQTT_BIND`/`EMQX_MQTT_PORT` 变量：

- `0.0.0.0:2883 -> 1883`：MQTT 宿主机映射端口（明文，公网建议改用 MQTTS 8883 或隧道）；
- `${EMQX_DASHBOARD_BIND:-127.0.0.1}:28083 -> 18083`：Dashboard 默认仅监听本机，开放局域网/Tailscale 时须用防火墙限制来源。

设备/后端接入 EMQX 有两条路径：

1. 公网直连：`服务器公网IP:2883`（明文 MQTT；EMQX 禁止匿名连接，认证仍然强制）。
2. Cloudflare Tunnel（TCP 转发）：`mqtt.example.com:443 -> 宿主机 cloudflared -> 127.0.0.1:2883 -> EMQX 1883`。

约束与限制：

- Cloudflare Tunnel 对 TCP 类型服务不做 TLS 终结，只做字节流转发；需要加密时应在源站（EMQX 8883 TLS 监听器）提供证书。
- LuatOS（Air8000 等）的 `mqtt` 库只支持纯 MQTT/MQTTS，不支持 MQTT over WebSocket，因此不能走 Cloudflare 的 HTTP/WebSocket 类型入口。
- 2883 直连是明文传输；如需端到端加密，启用 EMQX 8883 TLS 并让客户端走 MQTTS。

## 前端路由

登录后所有页面每 5 秒检查新收件，显示站内弹窗、头部数量角标，浏览器标签标题显示「(N 条新短信) SMS Cluster Manager」。点击提醒进入短信首页，清除筛选并成功加载后清除对应提醒；刷新当前标签页保留未查看数量，退出登录时清理。首次打开不提示历史记录，发送短信和设备重复上报不增加数量。网页关闭后请使用已配置的通知渠道。

管理端使用 Hash 路由，保留以下页面：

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

菜单由路由元数据生成，不再包含 Locations、Settings 或数据管理。

## 后端 API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 数据库和 MQTT 健康状态 |
| POST | `/api/auth/login` | 登录 |
| GET | `/api/auth/verify` | 校验当前登录状态 |
| GET/PATCH/DELETE | `/api/devices`、`/api/devices/{device_id}` | 设备管理 |
| GET | `/api/sms` | 短信记录 |
| GET | `/api/sms/updates` | 新收件游标与数量，供网页提醒使用 |
| GET | `/api/commands` | 命令历史 |
| GET | `/api/commands/{command_id}` | 查询设备异步执行结果 |
| POST | `/api/devices/{device_id}/commands` | 下发单设备命令 |
| POST | `/api/commands/batch` | 向多台设备批量下发同一条命令 |
| CRUD | `/api/scheduled-sms` | 定时短信 |
| CRUD | `/api/notifications` | 通知渠道 |
| GET | `/api/data/export/sms` | 按筛选导出短信 CSV |

详细接口以 FastAPI OpenAPI 输出和 [backend/README.md](backend/README.md) 为准。

## MQTT 约定

| 方向 | 主题 | 用途 |
|---|---|---|
| 设备 → 后端 | `{device_model}/{device_id}/up/{event}` | 业务事件和关键错误上报 |
| 后端 → 设备 | `{device_model}/{device_id}/down/command` | 设备专属命令 |
| 设备 → 后端 | `{device_model}/{device_id}/status` | 在线/遗嘱状态，retain |

`{device_model}` 是主题第一段，例如 `air8000`、`air724ug` 或 `esp32c3`。后端不维护固定型号白名单，会按设备记录中的型号前缀下发命令。

设备关键错误使用 `device_error` 事件；设备在线/离线状态翻转时管理端生成 `device_offline`、`device_online` 通知事件。旧固件发来的 `device_log` 和 `incoming_call` 会被兼容性丢弃；定位事件和 AP 配网命令不属于当前协议范围。

## 后端运行日志

- 后端应用和 Uvicorn 日志写入 `LOG_DIR/<年份>/<月>-<日>.log`；
- `LOG_DIR` 默认是仓库根目录下的 `logs`，使用 Asia/Shanghai 日期切换文件；
- 设备的 Luatools USB 调试串口日志不会通过 MQTT 回传管理端。

## 通知密钥与出站安全

通知渠道的新建默认值统一由 `.env` 中的 `NOTIFY_*` 变量提供；未配置时管理端会提示，并允许在界面直接填写。同时也兼容旧版 `{ "env": "NOTIFY_*" }` 环境变量引用格式（引用名称受 `NOTIFY_*` 环境变量前缀隔离，不会读取其他进程变量）。

新建通知渠道默认订阅全部支持事件（收到短信、发送短信、设备错误、设备上线/离线、定时任务失败）。保存渠道时，token、密码、密钥和含凭据 URL 使用 `NOTIFICATION_ENCRYPTION_KEY`（Fernet）加密写入 SQLite，其他字段保持普通 JSON 字符串。管理端和 API 对敏感字段只返回配置状态与掩码，不返回完整值或数据库密文；修改渠道目标主机/地址时会清空旧密文要求重新输入，避免凭据被外带。`COMMAND_TOKEN` 仍只在 MQTT 发布瞬间注入，不进入命令记录或 API 响应。

通知出站请求强制限制为 `http`/`https` 协议（禁止 `file://` 等非 HTTP 协议），SMTP 启用标准 TLS 证书与主机名校验，默认阻断回环、云元数据与私网地址；如确需访问受信任的局域网自建服务（如内网 Gotify / VoceChat），可在 `.env` 显式配置 `NOTIFY_ALLOW_PRIVATE_URLS=true`。

## 短信导出

- 短信记录页可按设备、时间范围、号码、运营商、状态和内容筛选后导出 UTF-8 CSV（`GET /api/data/export/sms`）。
- CSV 每批读取 500 行并流式输出，公式前缀转换为安全文本。

## 验证

后端验证在项目根目录、已激活的 Python 3.12 虚拟环境中执行：

```powershell
python -B -m pytest -p no:cacheprovider backend\tests
```

前端验证在 `frontend/` 目录执行：

```powershell
Set-Location frontend
npm.cmd test
npm run build
```

上述本地 pytest 和 Vite 构建是默认验收方式；不要使用 Docker 或 `docker compose` 做测试/验证，除非任务明确要求部署检查。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
