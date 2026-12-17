export function deviceSnapshot(device) {
  try {
    const source = device?.raw_json ?? device?.capabilities_json
    const raw = typeof source === 'string' ? JSON.parse(source) : source
    return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
  } catch { return {} }
}

const pauseLabels = {
  unknown: '结果不确定，待核查',
  awaiting_result: '等待设备回执',
  identity_unverified: '待确认目标 SIM',
  card_changed: 'SIM 已变更，待重新绑定',
  sim_identity_mismatch: '目标 SIM 不匹配',
  firmware_upgrade_required: '设备固件需升级',
  deadline_exceeded: '已超过发送截止时间',
  retry_exhausted: '补偿次数已用完',
  send_failed: '发送失败，待处理',
  send_quarantined: '设备发送已隔离，需核查后重启',
}
export const pauseLabel = (task) => task?.handoff_device_id
  ? '等待旧设备停用任务'
  : pauseLabels[task?.paused_reason] || task?.paused_reason || ''
export const canResolveTask = (task) => ['unknown', 'send_failed', 'retry_exhausted', 'deadline_exceeded'].includes(task?.paused_reason)

// 仅发送编辑过的字段，避免改名称时重置补偿进度和下次发送时间。
export function taskPatch(original, next) {
  return Object.fromEntries(Object.entries(next).filter(([key, value]) => original[key] !== value))
}
