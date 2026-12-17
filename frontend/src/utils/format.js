// 后端日期通常带 +08:00；无时区值按项目约定视为北京时间。
export function formatTime(value) {
  if (!value) return '—'
  const text = String(value).replace('T', ' ')
  if (!/([+-]\d{2}:\d{2}|Z)$/i.test(text)) return text.replace(/\.\d+$/, '')
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  const p = Object.fromEntries(parts.map(({ type, value: part }) => [type, part]))
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second}`
}
export function formatSimSlot(simId) {
  if (simId === null || simId === undefined || simId === '') return '—'
  return `SIM ${simId}`
}
export function deviceDisplayLabel(device) {
  if (!device?.device_id) return '—'
  return device.alias ? `${device.alias} (${device.device_id})` : device.device_id
}
