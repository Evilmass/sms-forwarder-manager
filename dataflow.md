# 精简平台数据流

平台围绕“多设备短信接收 + 定时保号”组织数据。设备端保留自身通信和通知能力；管理端负责 MQTT 汇聚、核心记录持久化、远程命令和统一通知。

## 总览

```text
多型号设备
  │
  │ MQTT: {model}/{device_id}/...
  ▼
EMQX（禁止匿名、内置认证、连接限速）
  │
  ▼
FastAPI
  ├─ 设备状态 ───────────────► devices
  ├─ 短信收发 ───────────────► sms_messages ─► 通知渠道
  ├─ 命令结果 ───────────────► commands
  ├─ 定时保号 ───────────────► scheduled_sms_tasks
  ├─ device_error ───────────► 通知渠道（不落通用事件表）
  └─ REST API ───────────────► Vue 3 管理端
```

## 接入拓扑

设备与后端接入 EMQX 均通过纯 MQTT/MQTTS TCP：

```text
路径 A（公网推荐 MQTTS）：   设备 -> 服务器域名或IP:8883（TLS） -> EMQX 8883
路径 B（Cloudflare Tunnel）：设备 -> mqtt.example.com:443（CF 边缘）-> cloudflared -> 127.0.0.1:2883（或 8883）-> EMQX
```

限制：Cloudflare 对 TCP 隧道不做 TLS 终结；LuatOS 设备 `mqtt` 库只支持纯 MQTT/MQTTS，不支持 MQTT over WebSocket。明文 `2883` 默认仅绑定宿主机 `127.0.0.1`，EMQX 认证始终强制（禁止匿名）。

## 数据范围

活动数据库只保存核心业务数据：设备、短信、命令、定时短信、通知渠道、通知投递记录和登录尝试。定位、来电、通用事件、运行时设置和长期设备日志不属于活动 schema。

## MQTT 路由

| 方向 | 主题 | 处理方式 |
|---|---|---|
| 设备 → 后端 | `{device_model}/{device_id}/up/{event}` | 解析型号、设备和业务事件 |
| 设备 → 后端 | `{device_model}/{device_id}/status` | retain 在线/遗嘱状态 |
| 后端 → 设备 | `{device_model}/{device_id}/down/command` | 单设备命令 |

后端订阅 `+/+/up/+` 和 `+/+/status`。`device_model` 来自主题第一段，因此新增设备型号不需要修改后端代码。

## 设备状态

```text
boot/status/device_info/SIM 事件
  → 解析主题中的 model 和 device_id
  → 按 payload 中实际出现的字段更新 devices
  → 更新时间和在线状态
```

状态更新是字段级 merge。稀疏心跳不会用空值覆盖已有 IMEI、SIM、号码、运营商或网络信息；只有 `sim_removed` 等明确事件可以清除 SIM 字段。

设备在线后，如果存在待同步的设备端定时任务，后端会补发完整任务列表。

## 短信

### 接收短信

```text
设备收到短信
  → mqtt up/sms_received
  → 按 message_id 幂等写入 sms_messages
  → 更新设备最近在线时间
  → 向订阅 sms_received 的全局/设备渠道发送通知
  → 前端 SMS 页面查询展示
```

### 发送短信

```text
Web/API 创建 send_sms 命令
  → commands 保存不含密钥的 payload
  → 发布前临时注入 COMMAND_TOKEN
  → mqtt down/command
  → 设备发送短信
  → mqtt up/command_result + up/sms_sent
  → command_id 精确更新 commands
  → sms_sent 幂等写入 sms_messages
  → 按订阅规则触发通知
```

`COMMAND_TOKEN` 不进入数据库、REST 响应或日志。

## 已移除事件兼容

```text
旧固件来电事件
  → mqtt up/incoming_call
  → 兼容性丢弃：不写入任何表、不触发通知
```

## 定时短信双模式

### 管理端执行

```text
scheduled_sms_tasks 到期
  → worker 原子 claim
  → 创建并发布 send_sms 命令
  → 成功后计算下次执行时间
  → 失败时记录状态并触发 scheduled_sms_failed 通知
```

手动“立即执行”和后台 worker 使用同一 claim 语义，避免并发重复发送。

### 设备端执行

```text
设备端任务新增/修改/删除
  → 后端生成该设备的完整任务列表
  → 设备在线：立即发布 scheduled_sms_sync
  → 设备离线：标记 sync_pending
  → 下一次 boot/status 在线事件：补发完整列表
```

设备负责实际计时和发送，并保存任务定义、版本、执行进度和待确认结果；管理端保留期望配置及同步状态。发布同步命令后仍待同步，收到匹配版本与命令的成功回执才清除。任务按 UUID/revision 标识，切换执行方时等待旧设备确认移除；执行结果按 execution_id 去重并推进下一次时间。

## 关键错误与后端日志

```text
设备 device_error
  → MQTT handler
  → 更新设备心跳
  → 按订阅规则发送通知
```

旧固件的 `device_log` 仅兼容性触碰设备心跳后丢弃，不入 SQLite、不进入通知。后端应用日志独立写入 `LOG_DIR/<年份>/<月>-<日>.log`。

设备上下线通知由 `status`/`boot` 触发的状态翻转检测生成：

```text
在线状态翻转（status/boot 处理前后对比显式 online 字段）
  → device_offline / device_online 事件
  → 120s 去重窗口（NotificationDedup，防网络抖动刷屏）
  → 按订阅规则发送通知
```

## 通知渠道与密钥

```text
业务事件
  → 幂等/有效性判断
  → 按事件类型和 device_id 筛选渠道
  → 发送前解析 {"env":"VARIABLE_NAME"}
  → 投递到渠道
```

可订阅事件包括 `sms_received`、`sms_sent`、`device_error`、`device_offline`、`device_online` 和 `scheduled_sms_failed`。

通知敏感配置支持环境变量引用和加密的字面值。API 只返回掩码、变量名与配置状态；发送前解析环境或解密。缺失必要参数时禁止启用或测试。短信与渠道投递任务同事务落盘，worker 有限重试，最终失败保留记录。

设备端原有直接通知渠道仍可独立工作。为避免同一消息重复通知，应按部署策略选择管理端或设备端的事件订阅。

## 短信导出

```text
短信记录页筛选条件
  → GET /api/data/export/sms
  → 查询核心业务表
  → UTF-8 CSV 下载
```

只支持导出，不导入短信历史记录；统计与清理端点已移除。

## 已移除的数据流

下列路径不存在于当前管理端：

```text
location → locations/API/页面/命令
WiFi/AP 设置 → settings/API/页面
AP start/stop/status → 命令中心
来电 → calls/API/页面
配置导入导出 → 配置 JSON/API/页面
任意原始事件 → device_events/API/调试页面
设备日志 → SQLite/长期查询
数据统计/清理 → stats/cleanup API/页面
```

当前 schema v10 支持空库、现有 v10 与明确的 v6/v7/v8/v9 逐版本升级；升级前用 SQLite backup API 创建并验证一致性快照，再在事务中增量升级（含通知投递表、SIM 档案、定时重启计划及 `mqtt_dead_letters` 死信表）。其他版本保留原库并拒绝启动，不清库重建。操作与验证见 [可靠性记录](docs/reliability.md)。

## 前端读取

```text
/health                    → 头部 MQTT 状态
/api/dashboard/summary     → 设备/短信/命令统计、最近短信
/api/devices               → 设备管理
/api/sms                   → 短信记录
/api/scheduled-sms         → 双模式定时短信
/api/notifications         → 通知渠道
/api/commands              → 命令历史
/api/data/export/sms       → 按筛选导出短信 CSV
```

Dashboard 不展示 MQTT 统计卡，MQTT 仅在应用头部显示。
