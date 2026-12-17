# 安全政策 (Security Policy)

## 支持的版本

当前仅对 `main` 分支及最新 `0.3.x` 管理端版本提供安全修复与维护。

## 报告安全漏洞

如发现认证绕过、SSRF、注入、密钥泄露或 MQTT 协议级安全问题，请**勿**直接在公开 Issue 中披露细节：

1. 优先通过仓库页面 **Security -> Advisories -> Report a vulnerability**（GitHub Private Vulnerability Reporting）私密提交报告；
2. 报告请尽量包含受影响的模块、复现步骤、潜在影响与建议修复方案，便于快速确认与发布补丁。

## 部署安全检查清单

短信集群管理平台集中处理高敏感度短信验证码、设备远程控制权与多渠道通知密钥，生产部署前请逐项确认：

- **禁止提交真实环境文件**：`.env` 与 `.dev.env` 已加入 `.gitignore`，切勿使用 `git add -f` 提交真实凭据、密钥或 SQLite 数据库文件。
- **使用强随机密钥与 bcrypt 密码哈希**：保持 `ALLOW_INSECURE_DEFAULTS=false` 与 `AUTH_ENABLED=true`，按 `.env.example` 生成独立随机的 `JWT_SECRET`（≥32 字符）、`COMMAND_TOKEN`、`NOTIFICATION_ENCRYPTION_KEY`（Fernet 密钥）、`EMQX_ADMIN_PASSWORD`、`EMQX_NODE__COOKIE`、`MQTT_PASSWORD` 及 bcrypt 格式 `AUTH_PASSWORD`。
- **最小化公网暴露面**：
  - Web 前端务必经 HTTPS 反向代理（如 Nginx + TLS / Cloudflare）对外提供访问；当管理端位于外层反代或隧道之后时，请确保外层代理透传 `X-Forwarded-For` 并在 `.env` 中按实际代理 IP/网段配置 `TRUSTED_PROXY_IPS`，避免所有访客共用代理 IP 或被伪造头绕过限流，同时避免将 `LOGIN_BLOCK_SECONDS` 设为过长值（默认 `900` 秒）；
  - EMQX Dashboard 默认仅绑定 `127.0.0.1:28083`，若需局域网/VPN 访问请务必通过防火墙严格限制来源网段；
  - EMQX 明文 MQTT（`2883`）默认仅绑定 `127.0.0.1`；公网接入请使用默认开启的 `8883` MQTTS/TLS 监听器（按 README 准备好证书）或经 VPN/加密隧道接入，避免在公网明文传输凭据与短信内容；
  - 始终保持 `EMQX_ALLOW_ANONYMOUS=false`，并为每台设备与后端分配独立账号。
- **限制出站通知地址**：默认 `NOTIFY_ALLOW_PRIVATE_URLS=false`，强制仅允许 `http`/`https` 并阻断回环、云元数据与私网地址；仅在部署受信任的局域网自建通知服务（如内网 Gotify / VoceChat）时才显式开启。
- **妥善保管日志与数据库**：保持 `LOG_SENSITIVE_VALUES=false`；向公开 Issue 粘贴日志前请人工复查并脱敏所有凭据、Webhook、手机号与短信内容；宿主机 `data/` 和 `logs/` 目录建议仅授予运行用户最小读写权限。
