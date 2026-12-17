# SMS Cluster Manager Agent 指令

本仓库 skill 主入口：`.agents/skills/sms-forwarder-manager/SKILL.md`。处理后端 Python (`backend/`)、前端 Vue3 (`frontend/`)、Docker 部署时先读该 skill。

## 硬约束

- 后端密钥、密码、token 一律从环境变量读取（`config.py` Settings dataclass），禁止硬编码。
- EMQX 生产安全配置：禁止匿名连接（`EMQX_ALLOW_ANONYMOUS=false`），强制内置数据库认证，配置连接速率限制。不擅自降低安全门槛。
- 前端 `AppLayout.vue` 头部 MQTT 连接状态标签（`el-tag` "MQTT 已连接/离线"）必须保留，通过 `/health` 轮询。
- 全局新短信提醒由 `useSmsAlerts` 每 5 秒查询 `/api/sms/updates`，按入库 ID 只统计收件；首次建立基线，未查看数量保存在当前标签页 sessionStorage。点击提醒后短信首页成功加载才确认对应游标，退出清理轮询和标题；保持后台标签页提醒。
- 前端 `Dashboard.vue` 统计卡片仅展示设备数、短信数和命令数，并保留设备基础信息和最近短信；不展示 MQTT 状态。
- 管理端使用浅色青绿主题；高级字段保留在详情，批量控制仅选中后显示。页面通过 `usePageData` 注册头部刷新，轮询保留数据和编辑状态；结果不确定不能显示成功。
- 界面交互改动运行 `npm.cmd test`、`npm.cmd run build` 和 `npm.cmd run test:ui`；浏览器测试只用请求拦截和合成数据，不向实际设备发命令。截图与说明见 `docs/ui-optimization.md`。
- 不得擅自修改部署配置值（EMQX 端口、认证密码、JWT secret、FRONTEND_PORT 等），除非用户明确要求。
- 数据库时间统一 Asia/Shanghai (UTC+8)；日志和通知中禁止 emoji。本地开发调试日志允许打印完整配置值、token、API key、手机号和短信正文，便于排障；仍禁止新增硬编码真实凭据。
- 后端本地开发和测试使用 Python 3.12 虚拟环境（如 `venv` 或 Conda），Windows 环境注意避开应用商店占位 `python`。
- Agent 验证默认使用前后端本地开发环境：后端运行本地 pytest，前端运行本地 Vite 构建；不要使用 Docker 或 `docker compose` 做测试/验证，除非用户明确要求部署检查。
- 保留用户已有改动，遇到无关脏改动不擅自回退。
- 平台支持多种设备型号（air8000 / air724ug / esp32c3 等），MQTT 主题第一段为设备型号前缀。新增设备型号时后端无需修改代码。
- 不提供定位、WiFi/AP 设置、通用事件调试或设备实时日志；旧 `device_log` 仅兼容性丢弃，关键错误继续使用 `device_error` 通知。

## 工作边界

- `backend/` = Python 3.12 + FastAPI REST API + 常驻 MQTT 客户端 + SQLite 持久化。
- `frontend/` = Vue3 + ElementPlus SPA，独立通过 Nginx 提供。
- `docker-compose.yml` = EMQX + 后端 + 前端三服务编排。
- MQTT 主题约定：`{device_model}/{device_id}/up/{event}` / `{device_model}/{device_id}/down/command`，支持多设备型号集群接入。
- EMQX 接入拓扑：`docker-compose.yml` 默认暴露 `0.0.0.0:8883->8883`（MQTTS TLS），明文 MQTT 默认仅绑定本机 `${EMQX_MQTT_BIND:-127.0.0.1}:2883->1883`（供本机开发与宿主机 cloudflared 隧道转发）；Dashboard 默认绑定 `${EMQX_DASHBOARD_BIND:-127.0.0.1}:${EMQX_DASHBOARD_PORT}:18083`。CF 对 TCP 不做 TLS 终结，LuatOS 设备 `mqtt` 库不支持 MQTT over WebSocket。
- 修改后端后运行 `python -B -m pytest -p no:cacheprovider backend\tests` 验证。
- 修改前端后运行 `npm run build`（在 `frontend/` 目录）验证构建无错误。
- 核心流程修改同时运行前端 `npm.cmd test`，覆盖命令回执、超时和卸载清理。
- 当前数据库 schema v10；支持 v6/v7/v8/v9 一致性备份后逐版本事务升级，禁止清库重建；v6/v7 升级旧任务先暂停核卡，v8 → v9 增加 `devices.reboot_schedule_json`，v9 → v10 增加 `mqtt_dead_letters` 死信表并接入 `MqttService` 毒丸消息隔离。迁移、回退及真机验证边界见 `docs/reliability.md`。
- MQTT 固定客户端 ID、持久会话、检查 SUBACK；短信和通知投递任务在同一事务落盘后才确认消息。
- 同步成功以匹配命令及版本的设备回执为准，发布成功不等于执行成功；未知结果禁止自动重发。执行模式交接须等旧执行方确认停用。
- 核心能力见 `docs/core-features.md`：短信事务后发送鉴权 `sms_receipt`，兜底终态按消息 ID 对账；SIM 按 ICCID 管理，保号任务要求身份协议 1/结果协议 2。仅确定未提交发送可有限补偿；unknown 经 `/resolve` 核查，迁移不能绕过交接。
- `SimCards.vue` 提供卡片档案与 30–600 秒临时优先收信；`ScheduledSMS.vue` 编辑只提交变更字段，不能因改名重置周期。保留 MQTT 头部状态与仪表盘三项统计。
- 设备页定时重启通过 `reboot_schedule_service.py` 保存并同步，设备本地按北京时间执行；只对能力协议 1 的设备下发。匹配命令和版本成功回执才生效，离线保留待同步，同版本幂等重试不能立即重启。编辑携带 version 防覆盖；删除设备先确认关闭计划。
- 后端直接运行依赖只在 `pyproject.toml` 声明，生成 `backend/requirements.txt` 精确锁文件后安装并测试；Element Plus 保持组件/样式按需引入。
