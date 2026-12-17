# 可靠性实施与升级记录

本记录覆盖设备端与管理端的可靠性和精简工作。未改变设备配置、部署端口、网络入口或真实凭据；未操作生产数据库、部署服务或推送远端。

## 已实现的行为

| 计划范围 | 实现与边界 |
|---|---|
| 命令与 SIM | MQTT token 与短信白名单分别鉴权，共用设备命令路由；持久化有界命令记录，处理中和不确定命令不重发。轮询、手动切卡、指定 SIM 发信共用互斥，就绪绑定槽位与切换代次。收信入口立即保存内容与槽位。 |
| MQTT 与 KV | 管理端固定客户端 ID、持久会话、手动确认、检查 SUBACK；短信及通知投递任务事务提交后才确认。格式错误丢弃并计数，临时入库失败重试且停机不确认。设备校验客户端与消息 ID，保留 retain；KV 双区分片最后提交索引，序号每次预留 64 个。dump 等发送确认后删除。 |
| 定时任务 | 设备保存任务定义、同步版本、UUID、修订号和执行进度。本地任务使用独立来源。管理端等待匹配版本、匹配命令的成功回执才清除待同步。执行结果携带执行 ID、计划时间与下一次时间，重复或旧结果不回退进度。 |
| 执行方交接 | 从设备执行改为管理端执行或改派设备时，等待原设备确认移除任务，再允许新执行方领取。领取与修改使用事务；未结束的管理端执行不能直接切换模式。后端以任务 UUID、修订号和计划时间生成确定命令 ID，恢复时不重复发布已有执行意图。 |
| 通知 | 保留 8 种渠道。HTTP 成功还需检查业务结果；VoceChat 支持官方整数消息 ID 和兼容的 code=0 响应，SMTP 检查收件人拒收。SQLite `notification_deliveries` 按业务事件与渠道 UUID 去重、领取、重试与记录最终失败。 |
| 查询与页面 | 设备筛选、排序、分页由 SQLite 执行；选择器请求轻量字段并共享缓存。CSV 每批 500 行，危险公式前缀转义为文本。命令页面按 command_id 区分已下发、成功、失败、不确定，等待超时不自动重发。Element Plus 组件及样式按需引入。 |

`GET /api/commands/{command_id}` 返回单条命令状态。超过 120 秒未收到终态的已排队/已发布/处理中命令在查询时转为 `unknown`；迟到的有效终态可解除不确定，已成功/失败的终态不被旧结果覆盖。前端离开页面后清理轮询。

新设备状态含 `schedule_sync_protocol=1`、`schedule_sync_version`。管理端仍发送旧设备可识别的任务 ID、相对延迟和间隔；缺少新版本字段的旧设备回执只能确认其原始命令所携带的版本。旧固件的重启任务恢复和发送去重能力不会因管理端升级自动获得，应逐批升级设备。

## 存储与诊断

- `/health` 仅公开返回最小健康状态（`ok`、`database.ok`、`mqtt.enabled/connected/subscribed`），避免向未鉴权访问者暴露数据库路径或底层错误详情；原头部 MQTT 标签继续使用该接口。内部诊断计数保留在 `Database.delivery_diagnostics()`、`Database.mqtt_dead_letter_count()` 与 `MqttService.status()` 中。
- 设备状态 `diagnostics` 包含 MQTT 排队/持久化失败/溢出/未持久化数、收信队列溢出、发信隔离状态、通知队列、定时结果队列与序号降级计数。计数为本次启动的运行诊断。
- 设备 KV 每片最多 3000 字节，默认每份快照最多 64000 字节，双区切换需要保留旧区的空间。沿用 `config.lua` 原容量限制：MQTT 最多持久化 16 项、单条负载最多 2048 字节；超出部分留在内存并明确计数。不能把 RAM 入队理解为掉电不丢失。
- 定时发送先持久化执行意图；断电恢复时补报 `unknown`，不重发该周期。结果独立于任务定义保存到 MQTT 确认，最多 64 项；满时暂停新执行。Flash 读写失败时保留旧快照，涉及执行意图的操作失败关闭。
- 底层短信回执没有可用请求 ID：发送超时、发送期间拔卡等不确定情况会隔离本次启动的后续发送，收信和 SIM 轮询继续。核对运营商/收件方后重启设备解除隔离，不应把旧命令换 ID 自动重发。
- 管理端投递最多尝试 3 次；失败后分别等待 30、60 秒，领取租约 120 秒，进程重启可回收过期租约。记录保留 `attempts`、`last_error` 等信息。HTTP/SMTP 已接收但客户端未记录成功的断电窗口仍可能重复通知，外部通知不保证恰好一次。
- 设备端显式启用直推时继续独立发送；同一事件同时启用两端通知会重复。设备端重试仍按现有 `NOTIFY.max_retry`、`retry_interval_ms` 执行。

## schema v6/v7/v8/v9 → v10

v7 新增通知投递与任务同步记录；v8 增加 `sim_cards` 和任务的目标 ICCID、最近成功、截止、补偿、暂停与核查字段；v9 增加 `devices.reboot_schedule_json`（默认 `{}`）；v10 增加 `mqtt_dead_letters` 死信表并接入 MQTT 消费链路，防止单条不可恢复的畸形消息阻塞 Paho 网络线程。支持空库、当前 v10 和 v6/v7/v8/v9 逐版本升级；每个升级阶段先生成一致性备份，再事务添加字段或表。v6/v7 旧任务保留 UUID、内容与历史，暂停为 `identity_unverified`，升级设备并在任务编辑中重新核对卡片后恢复。v8 → v9 → v10 不改变已有任务进度，也不启用定时重启或自动通知。

1. 停止旧后端的写入与调度，保留原版本代码、数据库路径、环境文件和原通知加密密钥。多后端实例不得共享同一 MQTT 客户端 ID。
2. 在 Python 3.12 虚拟环境中用 SQLite backup API 生成一致副本；不要只复制正在使用的 `.db` 而遗漏 WAL。以下路径需替换为实际路径，命令不会启动服务：

   ```powershell
   python -c "from backend.db import Database; print(Database(r'C:\path\manager.db').backup_database('pre-upgrade'))"
   ```

3. 先在备份副本上执行 `Database(副本路径).init()`，检查 `PRAGMA user_version` 为 10、`PRAGMA quick_check` 为 `ok`，核对核心表行数和通知配置解析。该过程无 MQTT/通知发送。自动备份分别命名为 `*.before-v7-时间戳.db`、`*.before-v8-时间戳.db`、`*.before-v9-时间戳.db`、`*.before-v10-时间戳.db`；原本 v9 的数据库仅产生最后一个。
4. 副本验证后，在原路径启动新版后端完成升级，观察 `/health`、任务待同步状态和少量设备的回执。先升级管理端，再逐批升级设备。不要把旧回执当成最新版本确认。
5. 如需回退，先在网页关闭定时重启并等待设备确认，再停止新版后端，将匹配旧代码的 v6/v7/v8/v9 升级前快照通过 SQLite backup API 恢复到**一个新文件路径**，核对版本、`quick_check=ok` 和核心数据；让旧版后端的 `DB_PATH` 指向该文件并使用原加密密钥。保留升级后的原库和 WAL 以便核查、补偿升级后新增的业务数据；不要把旧代码直接连接更高 schema 版本，也不要覆盖仍打开的数据库。仅回退管理端不能取消设备中已保存的计划。

自动测试使用真实 v6 DDL 固定样本，验证原短信保留、自动备份仍为 v6、从备份恢复的新副本可再次升级。没有使用生产库做演练。

核心扩展的收件箱不受 MQTT 单负载 2048 字节快照限制：短信独立保存于最多 64 项/128000 字节的双区快照，按稳定 ID 补传，管理端事务提交后通过 `sms_receipt` 确认。自动通知模式另等投递结果；管理端失败且本地兜底耗尽时，须先确认失败状态已入库才释放设备副本。容量和硬件失败边界仍存在。

保号仅对确定未提交的失败做截止时间内有限补偿；发送结果未知暂停，发信前在设备 SIM 互斥内核对 ICCID。迁移等待旧执行方停用确认；离线缓存卡片不能覆盖新位置。`prioritize_sim` 为 30–600 秒，禁止连续续期，另一张卡完成轮询后才能再次优先。完整协议、界面和本轮测试结果见 [核心能力记录](core-features.md)，下方原可靠性阶段的结果保留为历史记录。

## 依赖与本地验证

后端直接运行依赖只在 `pyproject.toml` 声明，`backend/requirements.txt` 是生成的精确传递依赖锁定结果，不手动维护第二套版本范围。更新时在 Python 3.12 环境执行：

```powershell
uv pip compile pyproject.toml --universal --python-version 3.12 --output-file backend/requirements.txt
python -m pip install -r backend/requirements.txt
python -B -m pytest -p no:cacheprovider backend/tests
```

锁文件使用 `uv pip compile` 生成并在 Python 3.12 虚拟环境安装验证（Windows 环境未执行仅 Linux 适用的 uvloop 分支）；设备端测试工具为 `lupa`（Lua 5.4），独立于设备固件。

| 检查 | 本地结果 |
|---|---|
| 后端 pytest | 86 项通过，包括真实 ASGI 鉴权/校验、入库回滚、通知恢复、版本迟到/交接、1205 台设备分页、分批 CSV 和 v6 恢复 |
| 前端 `npm.cmd test` | 14 项通过，包括命令异步终态、超时不重发、卸载后不反馈 |
| 前端 `npm.cmd run build` | 通过；入口 JS 1094.46 → 639.87 kB，gzip 363.54 → 218.40 kB；入口 CSS 361.81 → 201.81 kB |
| 设备 `tests/run_lua_tests.py` | 9 项通过，包括 Lua 编译、鉴权/重启去重、SIM 互斥/空槽/单卡/热插拔、连续收信、迟到回执、KV 写失败、结果恢复及通知业务错误 |
| 设备 `static_check.ps1` | 通过 |

构建仍提示入口 chunk 大于 500 kB，以及第三方库 PURE 注解位置警告；未为隐藏警告而提高阈值。未进行浏览器交互人工验收、真实 Broker 离线重投、真实渠道投递或目标固件断电/双卡联调，未运行 Docker 验证。

真机验收应记录目标固件版本，覆盖 SMS_SENT/SMS_SEND_RESULT 是否成对、迟到回执时间、发信拔卡、空槽超时、切卡瞬间连续收信、断电后队列/任务恢复；Broker 验收应检查固定 ID 重连、SUBACK/ACL、后端离线重投与 retained 在线/遗嘱。当前通过的是可执行模拟与本地 ASGI 测试。

独立部署改进可采用 MQTTS、逐设备账号与主题 ACL；本次不修改现有部署。凭据轮换另行执行，通知密钥轮换须先用旧密钥解密并用新密钥重新加密存量数据，再替换运行密钥。

协议依据：[LuatOS fskv](https://wiki.luatos.com/api/fskv.html)、[LuatOS MQTT](https://wiki.luatos.com/api/mqtt.html)、[Paho Client](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)、[VoceChat Bot API 源码](https://github.com/Privoce/vocechat-server-rust/blob/master/src/api/bot.rs)。
