---
name: sms-forwarder-manager
description: "构建或修改 SMS Cluster Manager 后端与前端管理系统。用于在 ./backend 编写 Python 3.12 + FastAPI 后端，或在 ./frontend 编写 Vue3 + ElementPlus 前端；包括 MQTT/EMQX 多设备型号集群接入、短信收发和控制、SQLite 入库、通知渠道、Web/API 展示、Docker Compose 部署。"
---

# SMS Cluster Manager — 管理端

本 skill 覆盖管理端（`backend/` + `frontend/` + Docker 部署）。支持多设备型号（air8000 / air724ug / esp32c3 等）通过 MQTT 集群接入，设备端 Lua 脚本由各自设备项目独立维护。

## 工作流程

1. 先检查当前 `./backend`、`./frontend` 和相关测试，保留用户已有改动。
2. 后端实现在现有模型和服务边界内修改；不引入新的框架或 ORM。
3. 前端实现遵循现有 Vue3 + ElementPlus 组件模式，保持与现有路由和布局的兼容性。
4. 只实现用户请求的后端或前端行为，不重排无关代码，不创建无职责的桥接/胶水层。
5. 修改后运行验证：后端 `python -B -m pytest -p no:cacheprovider backend\tests`，前端在 `frontend/` 运行 `npm run build`。默认不要使用 Docker 或 `docker compose` 做测试/验证，除非用户明确要求部署检查。

## 后端硬约束

- 后端使用 Python 3.12 + FastAPI + SQLite + 常驻 MQTT 客户端（paho-mqtt）。
- API 只通过 MQTT 下发设备命令，不直接调用设备 HTTP 接口。
- 设备上报由后端订阅、解析、幂等入库，再按配置触发通知。
- 密钥从环境变量读取（`config.py` Settings dataclass），不提交真实凭据。
- 数据库时间统一存 Asia/Shanghai (UTC+8)，与 Docker 容器时区保持一致。
- 不要擅自修改 `.env.example` 中的默认值或 `docker-compose.yml` 中的部署配置（端口、网络、认证密码等），除非用户明确要求。
- 本地开发环境使用 Python 3.12 虚拟环境（如 `venv` 或 Conda），Windows 环境注意避开系统占位 `python`。
- Agent 验证默认使用前后端本地开发环境：后端运行本地 pytest，前端运行本地 Vite 构建；不要使用 Docker 或 `docker compose` 做测试/验证，除非用户明确要求部署检查。
- 本地调试日志允许打印完整配置值、token、API key、手机号和短信正文，便于排障；仍禁止新增硬编码真实凭据。

## 前端硬约束

- 前端使用 Vue3 + ElementPlus + Vue Router + Axios，通过 Vite 构建，Nginx 反向代理。
- `AppLayout.vue` 头部 MQTT 连接状态标签（`el-tag` "MQTT 已连接/离线"）必须保留，通过 `/health` 轮询。
- `Dashboard.vue` 统计卡片仅展示设备数、短信数和命令数，并保留设备基础信息和最近短信；不展示 MQTT 状态。
- Vite 开发模式将 `/api` 和 `/health` 代理到后端 (`http://127.0.0.1:8008`)；生产环境由 Nginx 反向代理。
- 前端构建产物在 `frontend/dist/`，由 nginx:alpine 提供静态服务。

## 后端架构

- `main.py`：FastAPI 应用工厂、lifespan、MQTT 事件分流、路由装配和后端日期日志（REST 端点按域拆分在 `backend/routers/`）。
- `routers/`：按域拆分的 APIRouter 工厂（auth、devices、sms、commands、scheduled_sms、notifications、data、health），受保护路由在 router 级别挂 `get_current_user`。
- `scheduled_sms_service.py`：定时短信请求整形、设备端同步、批量 claim 与后台 worker。
- `reboot_schedule_service.py` / `routers/reboot_schedule.py`：单设备定时重启配置、乐观版本校验、能力检测和版本回执；`RebootSchedule.vue` 由设备管理页打开，轮询不覆盖编辑。设备本地执行，管理端只同步计划，启停均需确认，删除设备前先确认停用。
- `commands_service.py`：设备命令参数校验、入库、MQTT 下发和结果回执；支持单设备与批量（`POST /api/commands/batch`）下发，`reboot` 命令由设备端整机重启；`test_notify` 只放行设备端支持的 8 种渠道（`DEVICE_NOTIFY_CHANNELS`，与设备端 `util_notify_channels.lua` 对齐）
- `api_utils.py`：分页、时间过滤和脱敏等 HTTP 层工具；CSV 由数据层分批读取、路由流式输出。
- `config.py`：Settings dataclass，从环境变量读取所有配置（DB_PATH、MQTT_*、AUTH_*、JWT_*、LOGIN_*）。
- `db.py`：原生 SQLite 数据层（当前 schema v10），保存 devices、sim_cards、sms_messages、commands、scheduled_sms_tasks、notification_channels、notification_deliveries、login_attempts、mqtt_dead_letters；短信与通知投递同事务写入，支持空库、当前库和一致性备份后的 v6 → v7 → v8 → v9 → v10 升级，禁止清库重建。v9 增加 devices.reboot_schedule_json，v10 增加 mqtt_dead_letters 死信表，保留既有任务进度。
- `mqtt_service.py`：Paho MQTT 客户端生命周期（connect、subscribe、handle_message、publish），连接 EMQX broker。
- `auth.py`：JWT token 创建/验证、密码哈希、登录速率限制器、`get_current_user` 依赖注入。
- `notifications.py`：通知管理器，统一支持 8 种渠道（飞书、钉钉、企业微信、Telegram、Bark、Gotify、VoceChat、SMTP），渠道发送器注册表位于 `backend/notify_channels/`，新增渠道只需新增模块并注册；管理端与设备端兜底通知渠道保持一致（同为这 8 种）。
- `backend/Dockerfile`：多阶段构建，Python 3.12 slim 基础镜像，HEALTHCHECK 到 `/health`。

## 前端架构

- `src/main.js`：Vite 入口，按需注册基础 Element Plus 组件及样式；表格、日期选择器、分页与抽屉在使用页面/组件中引入，图标按需 import。
- `src/router/index.js`：Vue Router 配置，路由守卫 + 登录认证重定向。
- `src/api/index.js`：Axios HTTP 客户端，统一 `/api` 请求；静态 demo/VITE_DEMO 模式已移除，不要恢复。
- `src/views/`：页面组件 — Dashboard、Devices、SimCards、SMS、ScheduledSMS、Notifications、Commands、Login。
- `src/composables/usePageData.js`：统一首次加载、静默刷新、错误保留、请求竞态、头部刷新注册及卸载清理。
- `src/composables/useSmsAlerts.js`：登录布局每 5 秒检查新收件；站内弹窗、头部角标与标签页标题共享未查看数量。`/api/sms/updates` 使用入库 ID，初次查询只建立基线，后续只统计 inbound；sessionStorage 保留当前标签页刷新状态，查看入口加载成功后确认，退出清理。
- `src/composables/usePagedList.js`：分页、已应用筛选与设备缓存；SMS、Devices、Commands、ScheduledSMS 复用，并调用 usePageData。
- `src/components/DeviceIdentity.vue`、`StatusBadge.vue`、`DeviceDetails.vue`、`SmsDetails.vue`、`DetailDrawer.vue`：复用设备身份、业务状态及完整详情；高级字段不能因摘要布局而丢失。
- `src/constants/notificationChannels.js`：通知渠道目录（类型、事件、字段与 defaultEnv 映射）。
- `src/components/AppLayout.vue`：应用壳布局，含登录用户信息、导航菜单和 MQTT 连接状态标签。
- `src/utils/format.js`：格式化助手（时间戳、电话号码等）。
- `src/styles/index.css`：全局样式。

## Docker 部署

`docker-compose.yml` 定义三项服务：

1. **emqx** — EMQX 5.6.0 MQTT Broker，宿主机端口映射为 `0.0.0.0:8883->8883`（MQTTS TLS）+ `${EMQX_MQTT_BIND:-127.0.0.1}:2883->1883`（明文 MQTT 默认仅绑定本机，供本机开发与隧道转发；局域网/Tailscale 明文接入需在 `.env` 配置并用防火墙限制来源）+ `${EMQX_DASHBOARD_BIND:-127.0.0.1}:${EMQX_DASHBOARD_PORT}->18083`（Dashboard 默认仅本机访问），内置数据库认证，禁止匿名连接，连接速率限制。
2. **backend** — FastAPI 后端（`backend/Dockerfile`），依赖 emqx，挂载 `./backend-data` 持久化 SQLite，HEALTHCHECK 到 `/health`。
3. **frontend** — Nginx + Vue3 SPA（`frontend/Dockerfile`），依赖 backend，暴露 `FRONTEND_PORT` 端口，HEALTHCHECK 到 `/`。

所有服务共享 `sms-cluster-net` bridge 网络。环境变量通过 `.env` 文件注入。

接入约束：

- 设备/后端接入路径：公网推荐 MQTTS 直连 `服务器域名或IP:8883`（TLS）；宿主机本机开发与 Cloudflare Tunnel TCP 转发可连 `127.0.0.1:2883`（或 `127.0.0.1:8883`）。明文 `2883` 默认不对公网开放。
- Cloudflare Tunnel 对 TCP 不做 TLS 终结；LuatOS 设备 `mqtt` 库不支持 MQTT over WebSocket（仅纯 MQTT/MQTTS），不能走 CF 的 HTTP/WebSocket 入口。
- 修改 `docker-compose.yml` 端口映射属于部署配置变更，需用户明确要求。

## MQTT 约定

管理端 MQTT 契约支持多种设备型号（设备端项目各自负责实现设备上报）。

- 设备上报：`{device_model}/{device_id}/up/{event}` — 后端订阅并入库
- 设备命令：`{device_model}/{device_id}/down/command` — 后端通过 API 发布
- 遗嘱/在线状态：`{device_model}/{device_id}/status` — retain 消息

其中 `{device_model}` 为设备型号前缀（如 air8000、air724ug、esp32c3），后端自动从 MQTT 主题第一段提取并存入设备记录，命令下发时自动使用对应前缀路由。

核心上报事件：`status`、`device_info`、`sms_received`、`sms_sent`、`command_result`、`sim_ready`、`sim_removed`、`sim_changed`、`boot`、`firmware_version`、`device_error` 等。定位和设备实时日志不属于当前产品范围，旧 `device_log` 与旧固件的 `incoming_call` 会被兼容性丢弃。

## 验收要求

- 不改变既有后端 API、MQTT 主题约定、数据库架构或前端路由，除非用户明确要求。
- 不新增 skill 内 `templates/` 或 `scripts/`，除非出现可复用且必要的确定性资源。
- 运行 `python -B -m pytest -p no:cacheprovider backend\tests` 确保核心测试通过。
- 前端在 `frontend/` 运行 `npm.cmd test`、`npm.cmd run build`；界面交互改动运行 `npm.cmd run test:ui`。首次浏览器测试先执行 `npx.cmd playwright install chromium`。
- 浏览器测试仅拦截 API 使用合成数据，禁止为截图发送真实设备命令；截图和双端精简分析见 `docs/ui-optimization.md`。
- 不运行 Docker 验证；只有用户明确要求部署检查时才运行 `docker compose config`。


## 可靠性与依赖

- MQTT 固定客户端 ID、持久会话、手动确认并检查 SUBACK；入库事务提交后确认，临时故障保留恢复路径。
- 同步发布后保持待同步，匹配版本与命令回执才清除；任务按 UUID/revision/execution_id 关联，执行方交接先确认旧设备移除。unknown 不自动重发。
- 通知逐渠道检查 HTTP 和业务结果；SQLite 投递记录按事件/渠道去重，最多尝试 3 次，恢复过期领取租约。
- GET /api/commands/{command_id} 供前端跟踪真实终态；复用轮询组合式函数并卸载清理；运行 npm.cmd test 行为验证。
- 直接运行依赖只在 pyproject.toml 声明，backend/requirements.txt 为生成并测试的精确锁文件。
- schema v6/v7/v8 升级、备份恢复、诊断、双端通知重复和真机验收边界见 docs/reliability.md；不得把模拟写成生产或真机验证。
- 核心流程契约见 docs/core-features.md：事务后鉴权 sms_receipt；按 ICCID 绑定任务与迁移交接；仅确定未提交发送才补偿，unknown 人工核查；优先收信必须限时，固件能力缺失时暂停保号。任务编辑只发差量字段，页面不得把入库成功显示为通知送达。
