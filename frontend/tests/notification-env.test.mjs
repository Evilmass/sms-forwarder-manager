import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

const notificationSource = () => readFile(
  new URL('../src/views/Notifications.vue', import.meta.url),
  'utf8',
)

const catalogSource = () => readFile(
  new URL('../src/constants/notificationChannels.js', import.meta.url),
  'utf8',
)

const envExampleSource = () => readFile(
  new URL('../../.env.example', import.meta.url),
  'utf8',
)

const canonicalVariables = [
  'NOTIFY_FEISHU_WEBHOOK_URL',
  'NOTIFY_DINGDING_WEBHOOK_URL',
  'NOTIFY_WECOM_WEBHOOK_URL',
  'NOTIFY_GOTIFY_URL',
  'NOTIFY_GOTIFY_PRIORITY',
  'NOTIFY_TELEGRAM_BOT_TOKEN',
  'NOTIFY_TELEGRAM_CHAT_ID',
  'NOTIFY_BARK_KEY',
  'NOTIFY_BARK_ENDPOINT',
  'NOTIFY_VOCECHAT_SERVER_URL',
  'NOTIFY_VOCECHAT_API_KEY',
  'NOTIFY_VOCECHAT_TARGET_TYPE',
  'NOTIFY_VOCECHAT_TARGET_ID',
  'NOTIFY_SMTP_HOST',
  'NOTIFY_SMTP_PORT',
  'NOTIFY_SMTP_USERNAME',
  'NOTIFY_SMTP_PASSWORD',
  'NOTIFY_SMTP_FROM',
  'NOTIFY_SMTP_TO',
  'NOTIFY_SMTP_SSL',
  'NOTIFY_SMTP_STARTTLS',
]

test('notification environment variable examples and form metadata stay aligned', async () => {
  const [notifications, catalog, envExample] = await Promise.all([
    notificationSource(),
    catalogSource(),
    envExampleSource(),
  ])

  for (const variable of canonicalVariables) {
    assert.match(catalog, new RegExp(`['"]${variable}['"]`))
    assert.match(envExample, new RegExp(`^${variable}=`, 'm'))
  }
  assert.match(envExample, /^NOTIFICATION_ENCRYPTION_KEY=/m)
  assert.match(notifications, /notificationChannels/)

  assert.doesNotMatch(
    `${notifications}\n${catalog}`,
    /SMS_(?:WEBHOOK|FEISHU|DINGDING|WECOM|GOTIFY|NTFY|TELEGRAM|BARK|PUSHDEER|PUSHOVER|VOCECHAT|SMTP)/,
  )
})

test('new channels load env defaults without exposing saved secrets', async () => {
  const [notifications, catalog] = await Promise.all([
    notificationSource(),
    catalogSource(),
  ])

  assert.match(catalog, /type: 'secret'/)
  assert.match(notifications, /getNotificationDefaults/)
  assert.match(notifications, /loadDefaults\(form\.value\.type\)/)
  assert.match(notifications, /state\.masked/)
  assert.match(notifications, /未配置，请手动填写/)
  assert.match(
    notifications,
    /function configToForm\(type, config\) \{\s*const fields = \{ \.\.\.\(defaultFields\[type\] \|\| \{\}\) \}/,
  )
  assert.doesNotMatch(
    notifications,
    /function configToForm\(type, config\) \{\s*const fields = newChannelFields/,
  )
  assert.doesNotMatch(notifications, /\{ env: value \}/)
})
