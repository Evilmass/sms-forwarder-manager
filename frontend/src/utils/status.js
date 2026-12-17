const outcomes = {
  received: ['已收到', 'success'],
  sent: ['已发送', 'success'],
  success: ['执行成功', 'success'],
  succeeded: ['执行成功', 'success'],
  failed: ['执行失败', 'danger'],
  publish_failed: ['下发失败', 'danger'],
  unknown: ['结果不确定', 'warning'],
  pending: ['待发送', 'info'],
  queued: ['等待下发', 'info'],
  published: ['已下发，等待回执', 'info'],
  processing: ['设备执行中', 'info'],
}
export function statusPresentation(status) {
  const [label, type] = outcomes[status] || [status || '—', 'info']
  return { label, type }
}
export const commandLabels = {
  send_sms: '发送短信',
  switch_sim: '切换 SIM',
  device_info: '设备信息',
  report_status: '状态上报',
  set_poll_interval: '轮询间隔',
  test_notify: '测试通知',
  scheduled_sms_sync: '同步定时任务',
  reboot: '重启设备',
  reboot_schedule_sync: '同步定时重启',
}
export function parseObject(value, fallback = {}) {
  if (value && typeof value === 'object') return value
  try {
    return value ? JSON.parse(value) : fallback
  } catch {
    return fallback
  }
}
export function prettyJson(value) {
  const parsed = parseObject(value, null)
  return parsed == null ? String(value || '—') : JSON.stringify(parsed, null, 2)
}
export function parseCellInfo(device) {
  const info = parseObject(device?.raw_json).cell_info
  if (!info || typeof info !== 'object') return []
  return Array.isArray(info) ? info : [info]
}
