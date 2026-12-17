const stamp = '2026-09-16T17:36:20+08:00'
export const devices = [
  {
    device_id: 'test-air8000-01',
    alias: '办公室 · 主设备',
    device_model: 'air8000',
    is_online: true,
    sim_id: 0,
    msisdn: '13800000001',
    carrier_name: '中国移动',
    network: 'WiFi',
    signal: 26,
    mobile_status: '已注册',
    ip: '192.0.2.10',
    public_ip: '198.51.100.10',
    imei: '000000000000001',
    iccid: '00000000000000000001',
    imsi: '000000000000001',
    version: '002.000.002',
    rssi: -61,
    rsrp: -88,
    rsrq: -10,
    snr: 18,
    last_seen: stamp,
    raw_json: JSON.stringify({
      sim_priority_protocol: 1,
      sim_identity_protocol: 1,
      schedule_result_protocol: 2,
      notification_mode: 'auto',
      sim_priority: { active: false },
      diagnostics: { util_sms: { inbox_pending: 2, inbox_valid: true, inbox_persist_failures: 0 }, util_notify: { fallback_pending: 1 } },
      cell_info: [{ mode: 'LTE', mcc: 460, mnc: 0, cid: 1024, tac: 80, pci: 0, rsrp: -88 }],
    }),
  },
  {
    device_id: 'test-air8000-02',
    alias: '家庭备用机',
    device_model: 'air8000',
    is_online: true,
    sim_id: 1,
    msisdn: '13800000002',
    carrier_name: '中国联通',
    network: '4G',
    signal: 22,
    mobile_status: '已注册',
    last_seen: stamp,
    raw_json: '{}',
  },
  {
    device_id: 'test-air724-03',
    alias: '长期保号设备',
    device_model: 'air724ug',
    is_online: false,
    sim_id: 0,
    msisdn: '13800000003',
    carrier_name: '中国电信',
    network: '4G',
    signal: 9,
    mobile_status: '未注册',
    last_seen: '2026-09-15T11:08:03+08:00',
    raw_json: '{invalid',
  },
  {
    device_id: 'test-esp32-04',
    alias: '实验室设备',
    device_model: 'esp32c3',
    is_online: true,
    sim_id: null,
    signal: null,
    last_seen: stamp,
  },
  {
    device_id: 'test-air8000-05',
    alias: '仓库 · 接收终端',
    device_model: 'air8000',
    is_online: true,
    sim_id: 0,
    msisdn: '13800000005',
    carrier_name: '中国移动',
    network: 'WiFi',
    signal: 30,
    last_seen: stamp,
  },
]
export const messages = [
  {
    id: 1,
    device_id: devices[0].device_id,
    created_at: stamp,
    direction: 'inbound',
    sender: '10086',
    receiver: '13800000001',
    content: '【业务提醒】您的本月套餐已生效。感谢使用，祝您生活愉快。',
    status: 'received',
    sim_id: 0,
    iccid: devices[0].iccid,
  },
  {
    id: 2,
    device_id: devices[1].device_id,
    created_at: '2026-09-16T16:22:08+08:00',
    direction: 'inbound',
    sender: '10690000',
    receiver: '13800000002',
    content:
      '【测试服务】您的验证码为 000000，五分钟内有效。此消息仅用于界面验收，请勿用于真实业务。',
    status: 'received',
    sim_id: 1,
  },
  {
    id: 3,
    device_id: devices[0].device_id,
    created_at: '2026-09-16T15:00:00+08:00',
    direction: 'outbound',
    sender: '13800000001',
    receiver: '10086',
    content: '定时保号短信',
    status: 'sent',
    sim_id: 0,
  },
  {
    id: 4,
    device_id: devices[2].device_id,
    created_at: '2026-09-15T11:08:03+08:00',
    direction: 'outbound',
    sender: '13800000003',
    receiver: '10001',
    content: '测试发送结果不确定时的展示，等待核对设备回执。',
    status: 'unknown',
    error: '尚未收到设备回执',
    sim_id: 0,
  },
  {
    id: 5,
    device_id: devices[0].device_id,
    created_at: stamp,
    direction: 'outbound',
    sender: '13800000001',
    receiver: '13800000009',
    content: '这是一条发送失败的测试消息。',
    status: 'failed',
    error: 'SIM 未就绪',
    sim_id: 0,
  },
]
export const commands = ['succeeded', 'published', 'unknown', 'failed', 'publish_failed'].map(
  (status, i) => ({
    command_id: 'browser-command-' + i,
    command: ['report_status', 'send_sms', 'switch_sim', 'send_sms', 'device_info'][i],
    device_id: devices[i].device_id,
    created_at: stamp,
    status,
    error: status === 'failed' ? 'SIM 尚未就绪' : status === 'unknown' ? '尚未收到设备回执' : '',
    payload_json: JSON.stringify({ command: 'report_status', args: {} }),
    result_json: status === 'succeeded' ? JSON.stringify({ success: true, sim_id: 0 }) : null,
  })
)
export const tasks = [
  {
    id: 1,
    name: '主卡定期保号',
    expected_iccid: devices[0].iccid,
    last_success_at: stamp,
    deadline_at: '2026-10-04T10:00:00+08:00',
    device_id: devices[0].device_id,
    enabled: true,
    sim_id: 0,
    execution_mode: 'device',
    sync_pending: false,
    interval_days: 30,
    receiver: '10086',
    content: '定时保号短信',
    next_run_at: '2026-10-01T10:00:00+08:00',
    last_run_at: stamp,
    last_status: 'succeeded',
  },
  {
    id: 2,
    name: '备用卡保号',
    device_id: devices[1].device_id,
    enabled: true,
    sim_id: 1,
    execution_mode: 'device',
    sync_pending: true,
    interval_days: 90,
    receiver: '10010',
    content: '备用卡保号短信',
    next_run_at: '2026-11-01T09:00:00+08:00',
    last_run_at: stamp,
    last_status: 'published',
  },
  {
    id: 3,
    name: '管理端执行计划',
    device_id: devices[2].device_id,
    enabled: false,
    sim_id: 0,
    execution_mode: 'backend',
    interval_days: 180,
    receiver: '10001',
    content: '管理端定时短信',
    next_run_at: '2026-12-01T12:00:00+08:00',
    last_status: 'unknown',
    paused_reason: 'unknown',
    last_error: '执行结果不确定',
  },
]
export const cards = [{ iccid: devices[0].iccid, alias: '工作主卡', phone_number: devices[0].msisdn, carrier_name: '中国移动', device_id: devices[0].device_id, sim_id: 0, present: 1, observed_at: stamp, last_success_at: stamp }]
export const notifications = [
  {
    id: 1,
    name: '工作消息',
    type: 'feishu',
    enabled: true,
    device_id: null,
    events: ['sms_received', 'device_error'],
    config: { url: { configured: true, masked: 'https://example.test/***' } },
  },
  {
    id: 2,
    name: '设备状态通知',
    type: 'telegram',
    enabled: true,
    device_id: devices[0].device_id,
    events: ['device_online', 'device_error'],
    config: { bot_token: { configured: true, masked: '***' }, chat_id: 'test-chat' },
  },
  {
    id: 3,
    name: '备用邮件',
    type: 'smtp',
    enabled: false,
    device_id: null,
    events: [],
    config: {
      host: 'smtp.example.test',
      to: 'test@example.test',
      from: 'sender@example.test',
      username: { configured: true, masked: '***' },
      password: { configured: true, masked: '***' },
      ssl: true,
      port: 465,
    },
  },
]
// 请求全部拦截，浏览器测试不会接触运行中的后端、真实凭据或设备。
export async function installApi(page, options = {}) {
  const state = structuredClone({ devices, messages, commands, tasks, notifications, cards })
  Object.assign(state, {
    calls: [],
    failures: new Set(),
    offline: Boolean(options.offline),
    commandStatus: 'published',
    trackedCommands: {},
    rebootSchedules: {},
  })
  if (options.empty)
    for (const key of ['devices', 'messages', 'commands', 'tasks', 'notifications', 'cards']) state[key] = []
  if (options.loggedIn !== false)
    await page.addInitScript(() =>
      localStorage.setItem('sms_cluster_token', 'browser-test-session')
    )
  await page.route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (!path.startsWith('/api/') && path !== '/health') return route.continue()
    state.calls.push({
      path,
      method: request.method(),
      query: Object.fromEntries(url.searchParams),
      body: request.postDataJSON(),
    })
    const json = (data, status = 200) => route.fulfill({ status, json: data })
    if (state.failures.has(path)) return json({ detail: '测试网络故障' }, 503)
    if (path === '/health') return json({ mqtt: { connected: !state.offline } })
    if (path === '/api/auth/verify')
      return options.loggedIn === false
        ? json({ detail: 'not authenticated' }, 401)
        : json({ username: 'test' })
    if (path === '/api/auth/login') return json({ detail: 'retry in 60 seconds' }, 429)
    if (path === '/api/dashboard/summary')
      return json({
        stats: {
          devices: state.devices.length,
          sms: state.messages.length,
          commands: state.commands.length,
        },
        devices: state.devices,
        recent_sms: state.messages,
      })
    const paged = (items) => {
      const size = Number(url.searchParams.get('page_size') || 10),
        pageNumber = Number(url.searchParams.get('page') || 1)
      return { items: items.slice((pageNumber - 1) * size, pageNumber * size), total: items.length }
    }
    if (path === '/api/devices') {
      let items = state.devices
      if (url.searchParams.get('status'))
        items = items.filter((d) => d.is_online === (url.searchParams.get('status') === 'online'))
      return json(paged(items))
    }
    if (/^\/api\/devices\/[^/]+\/reboot-schedule(?:\/sync)?$/.test(path)) {
      const id = decodeURIComponent(path.split('/')[3])
      const device = state.devices.find(item => item.device_id === id)
      const schedule = state.rebootSchedules[id] ||= {
        enabled: false, time: '03:00', weekdays: [1, 2, 3, 4, 5, 6, 7], version: 0,
        ack_version: 0, sync_pending: false, sync_state: 'disabled', supported: id === devices[0].device_id,
        is_online: device.is_online, timezone: 'Asia/Shanghai', next_run_at: null,
        reported: { version: 0, clock_ready: true, persistence_valid: true },
      }
      if (request.method() === 'PUT') {
        const body = request.postDataJSON()
        if (body.version !== schedule.version) return json({ detail: '计划已被其他页面修改，请重新打开后编辑' }, 409)
        Object.assign(schedule, body, { version: body.version + 1, sync_pending: true,
          sync_state: schedule.supported ? 'pending' : 'unsupported',
          next_run_at: body.enabled ? `2026-09-21T${body.time}:00+08:00` : null })
      }
      return json(schedule)
    }
    if (/^\/api\/devices\/[^/]+$/.test(path) && request.method() === 'PATCH') {
      const d = state.devices.find(
        (d) => d.device_id === decodeURIComponent(path.split('/').at(-1))
      )
      Object.assign(d, request.postDataJSON())
      return json(d)
    }
    if (path === '/api/sms/updates') {
      const after = url.searchParams.get('after_id')
      if (after === null) return json({ latest_id: Math.max(0, ...state.messages.map((item) => item.id)), new_count: 0 })
      const incoming = state.messages.filter((item) => item.direction === 'inbound' && item.id > Number(after))
      return json({ latest_id: Math.max(Number(after), ...incoming.map((item) => item.id)), new_count: incoming.length })
    }
    if (path === '/api/sms') return json(paged(state.messages))
    if (path === '/api/sim-cards') return json(paged(state.cards.filter((card) => !url.searchParams.get('device_id') || card.device_id === url.searchParams.get('device_id'))))
    if (path.startsWith('/api/sim-cards/') && request.method() === 'PATCH') {
      const card = state.cards.find((item) => item.iccid === decodeURIComponent(path.split('/').at(-1)))
      Object.assign(card, request.postDataJSON())
      return json(card)
    }
    if (path === '/api/commands' && request.method() === 'GET') return json(paged(state.commands))
    if (
      path === '/api/commands/batch' ||
      /^\/api\/devices\/[^/]+\/commands$/.test(path) ||
      path.endsWith('/run-now') ||
      path.endsWith('/scheduled-sms/sync')
    ) {
      const body = request.postDataJSON() || {}
      const command = {
        command_id: 'tracked-browser-command',
        command: body.command,
        published: true,
        status: 'published',
      }
      state.trackedCommands[command.command_id] = command
      if (path.endsWith('/batch'))
        return json({
          total: body.device_ids.length,
          succeeded: body.device_ids.length,
          results: body.device_ids.map((device_id) => ({
            ...command,
            command_id: command.command_id + '-' + device_id,
            device_id,
            ok: true,
          })),
        })
      if (path.endsWith('/run-now') || path.endsWith('/sync')) return json({ ok: true, command })
      return json(command)
    }
    if (path.startsWith('/api/commands/'))
      return json({ ...state.trackedCommands[path.split('/').at(-1)], command_id: path.split('/').at(-1), status: state.commandStatus })
    if (path === '/api/scheduled-sms' && request.method() === 'GET') return json(paged(state.tasks))
    if (path.endsWith('/resolve')) {
      const task = state.tasks.find((item) => item.id === Number(path.split('/').at(-2)))
      Object.assign(task, { paused_reason: null, resolution_note: request.postDataJSON().note })
      return json(task)
    }
    if (path.startsWith('/api/scheduled-sms')) return json({ ok: true, ...request.postDataJSON() })
    if (path === '/api/notifications/global')
      return json(state.notifications.filter((n) => !n.device_id))
    if (path.startsWith('/api/notifications/defaults/'))
      return json({
        fields: { url: { configured: true, sensitive: true, masked: 'https://example.test/***' } },
      })
    if (path === '/api/notifications' && request.method() === 'GET')
      return json({ items: state.notifications })
    if (path.startsWith('/api/notifications')) return json({ ok: true })
    if (path === '/api/data/export/sms')
      return route.fulfill({
        status: 200,
        contentType: 'text/csv',
        headers: { 'Content-Disposition': 'attachment; filename="sms.csv"' },
        body: 'content\r\ntest\r\n',
      })
    return json({ detail: 'unhandled browser test route: ' + path }, 404)
  })
  return state
}
