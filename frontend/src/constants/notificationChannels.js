// 通知渠道目录：类型、可订阅事件、字段定义与表单默认值。
// 字段 defaultEnv 对应 .env / .env.example 中的通知默认值变量名。

export const channelTypes = [
    { label: '飞书', value: 'feishu' },
    { label: '钉钉', value: 'dingding' },
    { label: '企业微信', value: 'wecom' },
    { label: 'Telegram', value: 'telegram' },
    { label: 'Bark', value: 'bark' },
    { label: 'Gotify', value: 'gotify' },
    { label: 'VoceChat', value: 'vocechat' },
    { label: 'SMTP 邮件', value: 'smtp' },
]

export const eventOptions = [
    { label: '收到短信', value: 'sms_received' },
    { label: '发送短信', value: 'sms_sent' },
    { label: '设备错误', value: 'device_error' },
    { label: '设备离线', value: 'device_offline' },
    { label: '设备上线', value: 'device_online' },
    { label: '定时任务失败', value: 'scheduled_sms_failed' },
]

// 设备端兜底通知渠道（与设备 scripts/config.lua 的 NOTIFY.channels 对齐）。
// 管理端可配置完整渠道目录，但下发 test_notify 时只允许这 8 种。
export const deviceNotifyChannels = [
    { label: '飞书', value: 'feishu' },
    { label: '钉钉', value: 'dingding' },
    { label: '企业微信', value: 'wecom' },
    { label: 'Telegram', value: 'telegram' },
    { label: 'Bark', value: 'bark' },
    { label: 'Gotify', value: 'gotify' },
    { label: 'VoceChat', value: 'vocechat' },
    { label: 'SMTP 邮件', value: 'smtp' },
]

export const channelFields = {
    feishu: [{ key: 'url', label: 'Webhook 地址', type: 'secret', required: true, defaultEnv: 'NOTIFY_FEISHU_WEBHOOK_URL' }],
    dingding: [{ key: 'url', label: 'Webhook 地址', type: 'secret', required: true, defaultEnv: 'NOTIFY_DINGDING_WEBHOOK_URL' }],
    wecom: [{ key: 'url', label: 'Webhook 地址', type: 'secret', required: true, defaultEnv: 'NOTIFY_WECOM_WEBHOOK_URL' }],
    gotify: [
        { key: 'url', label: '消息地址', type: 'secret', required: true, defaultEnv: 'NOTIFY_GOTIFY_URL' },
        { key: 'priority', label: '优先级', type: 'number', defaultEnv: 'NOTIFY_GOTIFY_PRIORITY' },
    ],
    telegram: [
        { key: 'bot_token', label: 'Bot Token', type: 'secret', required: true, defaultEnv: 'NOTIFY_TELEGRAM_BOT_TOKEN' },
        { key: 'chat_id', label: 'Chat ID', type: 'text', required: true, defaultEnv: 'NOTIFY_TELEGRAM_CHAT_ID', placeholder: '123456789 或 @channel_name' },
    ],
    bark: [
        { key: 'key', label: 'Device Key', type: 'secret', required: true, defaultEnv: 'NOTIFY_BARK_KEY' },
        { key: 'endpoint', label: '服务器地址', type: 'text', defaultEnv: 'NOTIFY_BARK_ENDPOINT', placeholder: 'https://api.day.app' },
    ],
    vocechat: [
        { key: 'server_url', label: '服务器地址', type: 'text', required: true, defaultEnv: 'NOTIFY_VOCECHAT_SERVER_URL', placeholder: 'https://vocechat.example.com' },
        { key: 'api_key', label: 'API Key', type: 'secret', required: true, defaultEnv: 'NOTIFY_VOCECHAT_API_KEY' },
        { key: 'target_type', label: '目标类型', type: 'select', defaultEnv: 'NOTIFY_VOCECHAT_TARGET_TYPE', options: [{ label: '用户', value: 'user' }, { label: '群组', value: 'group' }] },
        { key: 'target_id', label: '目标 ID', type: 'text', required: true, defaultEnv: 'NOTIFY_VOCECHAT_TARGET_ID' },
    ],
    smtp: [
        { key: 'host', label: 'SMTP 服务器', type: 'text', required: true, defaultEnv: 'NOTIFY_SMTP_HOST', placeholder: 'smtp.example.com' },
        { key: 'port', label: '端口', type: 'number', defaultEnv: 'NOTIFY_SMTP_PORT' },
        { key: 'username', label: '用户名', type: 'text', required: true, defaultEnv: 'NOTIFY_SMTP_USERNAME' },
        { key: 'password', label: '密码', type: 'secret', required: true, defaultEnv: 'NOTIFY_SMTP_PASSWORD' },
        { key: 'from', label: '发件人地址', type: 'text', defaultEnv: 'NOTIFY_SMTP_FROM' },
        { key: 'to', label: '收件人地址', type: 'text', required: true, defaultEnv: 'NOTIFY_SMTP_TO' },
        { key: 'ssl', label: '启用 SSL', type: 'switch', defaultEnv: 'NOTIFY_SMTP_SSL' },
        { key: 'starttls', label: '启用 STARTTLS', type: 'switch', defaultEnv: 'NOTIFY_SMTP_STARTTLS' },
    ],
}

export const defaultFields = {
    feishu: { url: '' },
    dingding: { url: '' },
    wecom: { url: '' },
    gotify: { url: '', priority: null },
    telegram: { bot_token: '', chat_id: '' },
    bark: { key: '', endpoint: '' },
    vocechat: { server_url: '', api_key: '', target_type: '', target_id: '' },
    smtp: { host: '', port: null, username: '', password: '', from: '', to: '', ssl: false, starttls: false },
}
