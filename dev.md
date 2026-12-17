# 本地开发与联调

本文档只描述精简后的短信接收保号平台。定位、WiFi/AP 设置、通用事件查询/注入和 Docker 验证不再属于本地开发流程。

## 环境要求

- Python 3.12 虚拟环境（如 `venv` 或 Conda）；
- Node.js 与 npm；
- 一个设备和后端均可访问、已启用认证的 MQTT Broker；EMQX 默认提供公网 MQTTS `8883`（TLS）与本机回环明文 `127.0.0.1:2883`（供本地开发或 Cloudflare Tunnel TCP 转发；Cloudflare 对 TCP 不做 TLS 终结）；
- 设备端 LuatOS `mqtt` 库不支持 MQTT over WebSocket，只能使用纯 MQTT/MQTTS；
- PowerShell 命令默认从仓库根目录执行。

部署端口、MQTT/EMQX 认证项和所有环境变量名称以 [.env.example](.env.example) 为准。不要把真实密码、token、API key、手机号或短信正文写进代码、测试和文档。

## 后端

首次准备：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .dev.env
```

编辑本地 `.dev.env`，至少完成数据库路径、MQTT 认证、登录认证、JWT 和命令 token 配置。宿主机运行后端时，MQTT 地址必须是宿主机可以解析的 Broker 地址；设备侧则必须使用设备可达的地址。

启动热重载服务：

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8008 --reload --env-file .dev.env
```

检查服务：

```powershell
Invoke-RestMethod http://127.0.0.1:8008/health
```

`/health` 同时返回数据库和 MQTT 状态。前端头部据此显示“MQTT 已连接/离线”；请求失败时应视为离线。

只调试页面、数据库或认证且暂时没有 Broker 时，可在当前 PowerShell 会话设置 `MQTT_ENABLED=false` 后启动后端。该模式不会真实下发命令。

## 前端

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite 将 `/api` 和 `/health` 代理到 `http://127.0.0.1:8008`。当前页面为：

```text
Dashboard / Devices / SimCards / SMS / ScheduledSMS
Notifications / Commands / Login
```

Locations、Settings、Calls 和 DataManagement 已删除。菜单由路由元数据生成。

## 设备 MQTT 联调

设备端和后端必须使用一致的 MQTT 用户名、密码及 `COMMAND_TOKEN`。主题格式为：

```text
{device_model}/{device_id}/up/{event}
{device_model}/{device_id}/down/command
{device_model}/{device_id}/status
```

后端从主题第一段识别设备型号，不要求把型号写进后端白名单。建议至少联调以下上行事件：

```text
boot
status
device_info
sms_received
sms_sent
command_result
sim_ready
sim_removed
sim_changed
device_error
```

定位事件不再保存或展示；AP/WiFi 配网命令不再接受；旧固件的 `incoming_call` 会被兼容性丢弃。系统不再提供通用事件注入 API，联调应通过测试 MQTT Broker、测试桩或后端自动化测试完成。

## 错误与日志联调

设备通过 `device_error` 上报崩溃和网络看门狗重启前的关键错误，管理端按通知订阅处理，不写通用事件表。Air8000 的 Luatools USB 调试日志仅在现场串口查看。后端运行日志写入 `LOG_DIR/<年份>/<月>-<日>.log`。

## 定时短信联调

- `backend` 模式：后端原子 claim 到期任务，再发布 `send_sms`；手动执行和 worker 不应重复发送；
- `device` 模式：任务增删改后向目标设备同步完整列表；设备离线时保留待同步标记，下一次 `boot/status` 在线上报后补发。

执行结果通过 `command_id` 精确关联命令记录。`COMMAND_TOKEN` 只出现在最终 MQTT wire payload，不得出现在数据库、API 响应或日志中。

## 通知渠道联调

通知渠道的新建默认值从 `.env` / `.dev.env` 中的 `NOTIFY_*` 读取；未配置时可直接提交明文字面值，后端会使用 `NOTIFICATION_ENCRYPTION_KEY`（Fernet）加密写入 SQLite，同时兼容 `{ "env": "NOTIFY_*" }` 环境变量引用格式。API 响应对敏感字段只返回 `configured` 与 `masked`，不返回完整密钥或密文。出站 URL 仅允许 `http`/`https`，默认阻断回环、云元数据与私网地址（局域网自建服务可按需设置 `NOTIFY_ALLOW_PRIVATE_URLS=true`）。

## 短信导出联调

- 导出直接使用短信记录页当前筛选条件调用 `GET /api/data/export/sms`，返回 UTF-8 CSV；
- 统计与清理端点（`/api/data/stats`、`/api/data/cleanup/*`）已移除。

## 验证

后端（在已激活的 Python 3.12 虚拟环境中）：

```powershell
python -B -m pytest -p no:cacheprovider backend\tests
```

前端：

```powershell
Set-Location frontend
npm run build
```

本地 pytest 和 Vite build 是默认验收方式。不要使用 Docker 或 `docker compose` 做测试/验证，除非任务明确要求部署检查。
