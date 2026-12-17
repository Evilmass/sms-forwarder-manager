import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

const source = async (path) => readFile(new URL(`../${path}`, import.meta.url), 'utf8')

test('router and menu keep only the streamlined pages', async () => {
  const router = await source('src/router/index.js')
  for (const route of [
    'dashboard',
    'devices',
    'sms',
    'scheduled-sms',
    'notifications',
    'commands',
  ]) {
    assert.match(router, new RegExp(`path: '${route}'`))
  }
  assert.doesNotMatch(
    router,
    /Locations\.vue|Settings\.vue|Logs\.vue|Calls\.vue|DataManagement\.vue|path: 'locations'|path: 'settings'|path: 'logs'|path: 'calls'|path: 'data-management'/,
  )
  assert.match(router, /meta: \{[^}]*menu: true/)
})

test('layout retains health-polled MQTT status and timer cleanup', async () => {
  const layout = await source('src/components/AppLayout.vue')
  assert.match(layout, /MQTT \{\{ mqttConnected \? '已连接' : '离线' \}\}/)
  assert.match(layout, /getHealth/)
  assert.match(layout, /clearInterval\(healthTimer\)/)
  assert.match(layout, /connected: false/)
})

test('dashboard restores full read-only device basics without removed features', async () => {
  const dashboard = await source('src/views/Dashboard.vue')

  assert.match(dashboard, /设备基础信息/)
  assert.match(dashboard, /dashboardDevices = computed/)
  assert.match(dashboard, /Number\(Boolean\(b\.is_online\)\) - Number\(Boolean\(a\.is_online\)\)/)
  assert.match(dashboard, /localeCompare\(String\(b\.device_id/)
  assert.match(dashboard, /\.slice\(0, 20\)/)
  const details = await source('src/components/DeviceDetails.vue')
  assert.match(dashboard, /DeviceDetails/)
  assert.match(dashboard, /DeviceIdentity/)
  for (const label of [
    '当前激活 SIM', '运营商', '本机号码', '网络', '公网 IP', '信号 CSQ',
    'RSSI', 'RSRP', 'RSRQ', 'SNR', 'IMEI', 'ICCID', '基站信息', '最后上报',
  ]) {
    assert.match(details, new RegExp(label))
  }
  assert.match(details, /parseCellInfo/)
  assert.match(dashboard, /usePageData/)
  assert.doesNotMatch(dashboard, /定位数|MQTT 已连接|MQTT 离线/)
})

test('device realtime logs and interval commands are removed', async () => {
  const router = await source('src/router/index.js')
  const api = await source('src/api/index.js')
  const commands = await source('src/views/Commands.vue')
  assert.doesNotMatch(router, /Logs\.vue|path: 'logs'/)
  assert.doesNotMatch(api, /realtime-logs|log-reporting|setLogIntervalCommand/)
  assert.doesNotMatch(commands, /set_log_interval|set-log-interval|日志上报间隔/)
})

test('dual scheduling, encrypted notification defaults and SMS export remain wired', async () => {
  const scheduled = await source('src/views/ScheduledSMS.vue')
  const notifications = await source('src/views/Notifications.vue')
  const catalog = await source('src/constants/notificationChannels.js')
  const sms = await source('src/views/SMS.vue')
  const api = await source('src/api/index.js')
  const dashboard = await source('src/views/Dashboard.vue')
  const devices = await source('src/views/Devices.vue')

  assert.match(scheduled, /backend/)
  assert.match(scheduled, /device/)
  assert.match(scheduled, /sync_pending/)
  assert.match(scheduled, /usePagedList/)
  assert.match(notifications, /getNotificationDefaults/)
  assert.match(notifications, /secretPlaceholder/)
  assert.match(notifications, /createNotification\(payload, copyFromId\.value\)/)
  assert.match(notifications, /configured/)
  assert.match(catalog, /scheduled_sms_failed/)
  assert.match(notifications, /notificationChannels/)
  assert.doesNotMatch(notifications, /incoming_call/)
  assert.match(notifications, /events: eventOptions\.map\(\(item\) => item\.value\)/)
  // 导出已移入短信记录页，按当前筛选条件导出 CSV
  assert.match(sms, /downloadDataCsv/)
  assert.match(api, /\/api\/data\/export\//)
  assert.doesNotMatch(api, /\/api\/data\/config\/|exportSystemConfig|downloadJson|\/api\/data\/stats|\/api\/data\/cleanup\//)
  assert.doesNotMatch(dashboard, /设备 SIM 状态|定位数|最近来电|recentCalls/)
  assert.match(devices, /运营商/)
})

test('demo mode is removed from the frontend bundle', async () => {
  const api = await source('src/api/index.js')
  const layout = await source('src/components/AppLayout.vue')
  const main = await source('src/main.js')

  assert.doesNotMatch(api, /DEMO_MODE|VITE_DEMO|demoApi|resetDemoData|isDemoMode/)
  assert.doesNotMatch(layout, /resetDemoData|handleResetDemo|演示数据/)
  // 图标按需引入，避免全量注册拖大构建体积
  assert.doesNotMatch(main, /ElementPlusIconsVue|app\.use\(ElementPlus/)
})

test('list pages share the paged list composable', async () => {
  const composable = await source('src/composables/usePagedList.js')
  assert.match(composable, /export function usePagedList/)
  assert.match(composable, /export function buildListParams/)

  for (const view of [
    'src/views/SMS.vue',
    'src/views/Devices.vue',
    'src/views/Commands.vue',
    'src/views/ScheduledSMS.vue',
  ]) {
    const content = await source(view)
    assert.match(content, /usePagedList/)
    // 各视图不再各自维护请求竞态代次与自动刷新生命周期
    assert.doesNotMatch(content, /let loadGeneration = 0/)
    assert.doesNotMatch(content, /useAutoRefresh/)
  }
})

test('test_notify only offers device supported channels', async () => {
  const commands = await source('src/views/Commands.vue')
  const catalog = await source('src/constants/notificationChannels.js')

  assert.match(commands, /deviceNotifyChannels/)
  for (const channel of [
    'feishu',
    'dingding',
    'wecom',
    'telegram',
    'bark',
    'gotify',
    'vocechat',
    'smtp',
  ]) {
    assert.match(catalog, new RegExp(`value: '${channel}'`))
  }
  for (const removed of ['pushdeer', 'pushover', 'ntfy', 'next_smtp_proxy']) {
    assert.doesNotMatch(
      catalog.split('deviceNotifyChannels')[1].split(']')[0],
      new RegExp(removed),
      removed,
    )
  }
  // 管理端渠道目录同样只保留这 8 种（webhook/pushdeer/pushover/ntfy/next-smtp-proxy 已移除）
  const channelTypes = catalog.split('export const channelTypes = ')[1].split(']')[0]
  for (const removed of ['webhook', 'pushdeer', 'pushover', 'ntfy', 'next_smtp_proxy']) {
    assert.doesNotMatch(channelTypes, new RegExp(`'${removed}'`), removed)
  }
})
