# SMS Cluster Manager 后端

后端是面向多设备短信接收保号平台的 Python 3.12 + FastAPI 服务，负责 MQTT 接入、SQLite 持久化、定时短信、通知分发、命令管理和认证。

当前后端不提供定位、WiFi/AP 配置、AP 命令、通用事件查询/注入或运行时 MQTT 设置接口。

## 本地运行

命令从仓库根目录执行，本地使用 Python 3.12 虚拟环境（如 `venv` 或 Conda）：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .dev.env
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8008 --reload --env-file .dev.env
```

运行日志按 Asia/Shanghai 日期追加到 `logs/<年>/<月>-<日>.log`；根目录可由
环境文件中的 `LOG_DIR` 调整。设备 `device_error` 只用于关键错误通知，不写入
SQLite；Luatools USB 调试日志不会回传后端。

环境变量名称和部署值以仓库根目录的 [.env.example](../.env.example) 为准。不要在代码、测试或文档中填写真实密码、token、API key 或手机号。

应用使用 FastAPI lifespan 初始化数据库、通知 worker、MQTT 客户端和定时短信 worker；导入 Python 模块不会初始化真实数据库。当前 schema v10，支持空库、现有 v10，以及自动一致性备份后的 v6/v7/v8/v9 逐版本事务升级。v9 添加 `devices.reboot_schedule_json`，v10 添加 `mqtt_dead_letters` 死信表，既有数据与任务进度保留。其他版本保留原库并报错，不清库。升级与回退操作见 [可靠性记录](../docs/reliability.md)。

## 核心模块

| 文件 | 职责 |
|---|---|
| `main.py` | 应用工厂、生命周期、MQTT 事件分流与路由装配 |
| `routers/` | 按域拆分的 REST 路由（auth、devices、sms、commands、scheduled_sms、notifications、data、health） |
| `scheduled_sms_service.py` | 定时短信请求整形、设备端同步、批量 claim 和后台 worker |
| `reboot_schedule_service.py` | 定时重启配置与版本同步，设备自行执行；boot/status 触发补同步 |
| `commands_service.py` | 设备命令校验、入库、MQTT 下发与结果回执（`test_notify` 仅放行设备端 8 种渠道） |
| `api_utils.py` | 分页、时间过滤、脱敏和 CSV 导出等 HTTP 工具 |
| `config.py` | 从环境变量构造 `Settings`，校验认证和密钥安全边界 |
| `db.py` | 原生 SQLite schema、查询、幂等写入和一致性备份 |
| `mqtt_service.py` | 常驻 paho-mqtt 客户端、订阅和命令发布 |
| `notifications.py` | 渠道默认值加载、敏感值加密、配置校验和异步分发 |
| `auth.py` | JWT、bcrypt 登录校验和登录限速 |

数据库时间统一为 Asia/Shanghai（UTC+8）。活动 schema 保存设备、SIM 档案、短信、命令、定时短信、通知渠道、通知投递记录和登录尝试；设备日志不落库。短信与投递任务同事务写入，提交后发送应用层确认；投递按事件与渠道去重，最多尝试 3 次。新接口 `GET/PATCH /api/sim-cards[/{iccid}]`、`POST /api/scheduled-sms/{id}/resolve` 与临时 `prioritize_sim` 命令使用既有鉴权，协议和边界见 [核心能力记录](../docs/core-features.md)。

## REST API

除 `/`、`/health` 和登录接口外，业务接口受当前认证配置保护。

### 认证与健康状态

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 服务信息 |
| GET | `/health` | 数据库和 MQTT 状态 |
| POST | `/api/auth/login` | 登录并获取 JWT |
| GET | `/api/auth/verify` | 验证 JWT；关闭认证时返回免登录状态 |

### 设备、短信和命令

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/devices` | 分页设备列表 |
| PATCH | `/api/devices/{device_id}` | 修改设备别名 |
| DELETE | `/api/devices/{device_id}` | 删除设备及其关联核心数据 |
| GET | `/api/sms` | 分页短信记录 |
| GET | `/api/commands` | 分页命令历史 |
| POST | `/api/devices/{device_id}/commands` | 创建并发布设备命令 |
| POST | `/api/commands/batch` | 向多台设备批量发布同一条命令 |

命令中心允许的业务命令包括：

```text
send_sms
switch_sim
device_info
report_status
set_poll_interval
test_notify
reboot
```

定位、AP 配网、话费/流量查询和 RNDIS 命令会被拒绝。命令通过 `command_id` 精确回写执行结果。数据库中的命令 payload 不含 `COMMAND_TOKEN`；后端仅在发布 MQTT 消息时将 token 临时注入 wire payload。

### 定时重启

定时重启使用独立鉴权接口：`GET/PUT /api/devices/{device_id}/reboot-schedule`、`POST /api/devices/{device_id}/reboot-schedule/sync`。PUT 完整提交 `enabled`、`time`（HH:MM）、`weekdays`（1–7，周一至周日，非空不重复）、读到的 `version`；过期编辑返回 409。响应含版本、确认版本、同步状态、北京时间下次计划及设备观察值。只发送 `reboot_schedule_sync`，不会立即发送 `reboot`。详情见 [定时重启](../docs/core-features.md#网页定时重启)。

### 定时短信

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/scheduled-sms` | 查询或新建任务 |
| PATCH/DELETE | `/api/scheduled-sms/{task_id}` | 修改或删除任务 |
| POST | `/api/scheduled-sms/{task_id}/run-now` | 原子 claim 后立即执行 |
| POST | `/api/devices/{device_id}/scheduled-sms/sync` | 向设备同步完整设备端任务列表 |

`execution_mode=backend` 由管理端 worker 执行；`execution_mode=device` 由设备执行。设备端任务增删改后同步完整列表，离线时保持待同步状态，并在设备下次在线上报后补发。

### 通知渠道

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/notifications` | 查询或新增渠道 |
| PATCH/DELETE | `/api/notifications/{channel_id}` | 修改或删除渠道 |
| POST | `/api/notifications/{channel_id}/test` | 测试渠道 |
| GET | `/api/notifications/global` | 查询全局渠道 |

渠道可绑定设备并订阅 `sms_received`、`sms_sent`、`device_error`、`device_offline`、`device_online`、`scheduled_sms_failed`。

新建渠道默认订阅全部支持事件。各字段的新建默认值从
`.env` 中的 `NOTIFY_*` 变量读取；未配置时管理端会提示并允许直接填写。保存后，
敏感字段使用 `NOTIFICATION_ENCRYPTION_KEY` 加密写入 SQLite，普通字段按原始
JSON 值保存。修改 `.env` 只影响之后新建的渠道，不覆盖已有渠道。

本地开发/测试（`ALLOW_INSECURE_DEFAULTS=true`）未配置该密钥时使用固定回退
密钥，保证加密链路可用且重启后数据可重复解密；生产环境必须配置独立随机密钥。

渠道列表和编辑接口对敏感字段仅返回 `configured` 与 `masked`，不会返回明文或
数据库密文。旧的 `{ "env": "..." }` 引用仍可读取，编辑保存后会转换为加密值。

### 短信导出

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/data/export/sms` | 按筛选条件导出短信 CSV |

导出由短信记录页的筛选条件驱动，返回 UTF-8 CSV；统计、清理和配置导入导出端点均已移除。

## MQTT 契约

后端订阅：

```text
+/+/up/+
+/+/status
```

完整主题：

| 方向 | 主题 |
|---|---|
| 上行事件 | `{device_model}/{device_id}/up/{event}` |
| 设备命令 | `{device_model}/{device_id}/down/command` |
| 在线状态 | `{device_model}/{device_id}/status` |

`device_model` 从主题第一段提取并保存，新增型号不要求修改后端。设备状态采用字段级更新；稀疏状态包不会清空旧字段，只有明确的 `sim_removed` 等事件可以清除 SIM 信息。

短信写入独立表并按稳定 ID 幂等。`device_error` 只更新设备心跳并触发订阅通知，不写通用事件表；旧固件的 `device_log` 会被丢弃。定位和未知通用事件不会形成可查询的通用事件记录。

后端自身运行日志写入 `LOG_DIR/<year>/<month>-<day>.log`，不属于设备数据范围。

## 测试

在仓库根目录已激活的 Python 3.12 虚拟环境中运行后端验收命令：

```powershell
python -B -m pytest -p no:cacheprovider backend\tests
```

默认不使用 Docker 或 `docker compose` 做测试/验证；只有明确的部署检查任务才运行部署相关命令。

## 网页新短信提醒接口

`GET /api/sms/updates` 使用现有登录鉴权。首次不传 `after_id`，返回当前入库 ID 基线与 `new_count=0`；后续传 `after_id`，返回该 ID 后收到的短信数量 `new_count` 与 `latest_id`，只统计 inbound。ID 来自入库顺序，补传的旧时间短信也能检测，返回值不包含正文且禁用缓存。网页每 5 秒检查，用于站内提醒及标签页未查看数量；无需数据库升级。
