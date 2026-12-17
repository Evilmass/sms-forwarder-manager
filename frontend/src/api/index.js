import axios from 'axios'

const http = axios.create({
    baseURL: '/',
    timeout: 15000,
    headers: { 'Content-Type': 'application/json' },
})

// ==================== Token 管理 ====================

const TOKEN_KEY = 'sms_cluster_token'

export function getToken() {
    return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token) {
    localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken() {
    localStorage.removeItem(TOKEN_KEY)
}

export function isAuthenticated() {
    return !!getToken()
}

// 请求拦截：自动附带 Authorization header
http.interceptors.request.use(
    (config) => {
        const token = getToken()
        if (token) {
            config.headers.Authorization = `Bearer ${token}`
        }
        return config
    },
    (err) => Promise.reject(err)
)

function errorMessage(err) {
    const detail = err.response?.data?.detail
    if (typeof detail === 'string' && detail) return detail
    if (Array.isArray(detail)) {
        return detail.map(item => item?.msg || String(item)).join('；')
    }
    if (detail && typeof detail === 'object') {
        return detail.message || JSON.stringify(detail)
    }
    return err.message || '请求失败'
}

// 普通请求仍直接返回 data；下载请求可通过 rawResponse 保留响应头。
// 失败时保留 AxiosError 本身，调用方仍可读取 status、response、config 等上下文。
http.interceptors.response.use(
    (res) => res.config?.rawResponse ? res : res.data,
    (err) => {
        if (err.response?.status === 401) {
            clearToken()
            // 不在登录页时跳转到登录页
            if (!err.config?.skipAuthRedirect && !window.location.hash.startsWith('#/login')) {
                window.location.hash = '#/login'
            }
        }
        const message = errorMessage(err)
        err.userMessage = message
        err.message = message
        return Promise.reject(err)
    }
)

// ==================== Auth ====================

export function login(username, password) {
    return http.post('/api/auth/login', { username, password })
}

export function verifyToken(config = {}) {
    return http.get('/api/auth/verify', config)
}

// ==================== Health ====================
export function getHealth() {
    return http.get('/health')
}

export function getDashboardSummary() {
    return http.get('/api/dashboard/summary')
}

// ==================== Devices ====================
export function getDevices(params = {}) {
    return http.get('/api/devices', { params })
}

export function deleteDevice(deviceId) {
    return http.delete(`/api/devices/${encodeURIComponent(deviceId)}`)
}

export function updateDevice(deviceId, data) {
    return http.patch(`/api/devices/${encodeURIComponent(deviceId)}`, data)
}

export function getRebootSchedule(deviceId) {
    return http.get(`/api/devices/${encodeURIComponent(deviceId)}/reboot-schedule`)
}

export function saveRebootSchedule(deviceId, data) {
    return http.put(`/api/devices/${encodeURIComponent(deviceId)}/reboot-schedule`, data)
}

export function syncRebootSchedule(deviceId) {
    return http.post(`/api/devices/${encodeURIComponent(deviceId)}/reboot-schedule/sync`)
}

export function getSimCards(params = {}) {
    return http.get('/api/sim-cards', { params })
}

export function updateSimCard(iccid, data) {
    return http.patch(`/api/sim-cards/${encodeURIComponent(iccid)}`, data)
}

// ==================== SMS ====================
export function getSMS(params = {}) {
    return http.get('/api/sms', { params })
}

export function getSMSUpdates(afterId) {
    return http.get('/api/sms/updates', { params: { after_id: afterId ?? undefined } })
}

// ==================== Commands ====================
export function getCommands(params = {}) {
    return http.get('/api/commands', { params })
}

export function getCommand(commandId) {
    return http.get(`/api/commands/${encodeURIComponent(commandId)}`)
}

export function sendDeviceCommand(deviceId, command, args = {}) {
    return http.post(`/api/devices/${encodeURIComponent(deviceId)}/commands`, {
        command,
        args,
    })
}

export function sendSmsCommand(deviceId, receiver, content, simId) {
    const args = {
        receiver,
        content,
    }
    if (simId !== undefined && simId !== null && simId !== '') {
        args.sim_id = Number(simId)
    }
    return sendDeviceCommand(deviceId, 'send_sms', args)
}

export function switchSimCommand(deviceId, simId) {
    return sendDeviceCommand(deviceId, 'switch_sim', {
        sim_id: simId,
    })
}

export function deviceInfoCommand(deviceId) {
    return sendDeviceCommand(deviceId, 'device_info')
}

export function reportStatusCommand(deviceId) {
    return sendDeviceCommand(deviceId, 'report_status')
}

export function rebootDeviceCommand(deviceId) {
    return sendDeviceCommand(deviceId, 'reboot')
}

export function setPollIntervalCommand(deviceId, intervalMs) {
    return sendDeviceCommand(deviceId, 'set_poll_interval', {
        interval_ms: intervalMs,
    })
}

export function testNotifyCommand(deviceId, channel) {
    return sendDeviceCommand(deviceId, 'test_notify', {
        channel,
    })
}

// 批量命令：向多台设备下发同一条命令（同参广播），返回逐台结果
export function sendBatchCommand(deviceIds, command, args = {}) {
    return http.post('/api/commands/batch', {
        device_ids: deviceIds,
        command,
        args,
    })
}

// ==================== Notifications ====================
export function getNotifications() {
    return http.get('/api/notifications')
}

export function createNotification(data, copyFrom) {
    return http.post('/api/notifications', data, {
        params: copyFrom ? { copy_from: copyFrom } : undefined,
    })
}

export function updateNotification(channelId, data) {
    return http.patch(`/api/notifications/${channelId}`, data)
}

export function deleteNotification(channelId) {
    return http.delete(`/api/notifications/${channelId}`)
}

export function testNotification(channelId) {
    return http.post(`/api/notifications/${channelId}/test`)
}

export function getGlobalNotifications() {
    return http.get('/api/notifications/global')
}

export function getNotificationDefaults(type) {
    return http.get(`/api/notifications/defaults/${encodeURIComponent(type)}`)
}

// ==================== Scheduled SMS ====================
export function getScheduledSms(params = {}) {
    return http.get('/api/scheduled-sms', { params })
}

export function createScheduledSms(data) {
    return http.post('/api/scheduled-sms', data)
}

export function updateScheduledSms(taskId, data) {
    return http.patch(`/api/scheduled-sms/${taskId}`, data)
}

export function deleteScheduledSms(taskId) {
    return http.delete(`/api/scheduled-sms/${taskId}`)
}

export function runScheduledSmsNow(taskId) {
    return http.post(`/api/scheduled-sms/${taskId}/run-now`)
}

export function resolveScheduledSms(taskId, data) {
    return http.post(`/api/scheduled-sms/${taskId}/resolve`, data)
}

export function syncScheduledSmsToDevice(deviceId) {
    return http.post(`/api/devices/${encodeURIComponent(deviceId)}/scheduled-sms/sync`)
}

// ==================== CSV 导出 ====================
async function readBlobError(blob, fallback) {
    if (!(blob instanceof Blob)) return fallback
    try {
        const payload = JSON.parse(await blob.text())
        return payload.detail || payload.message || fallback
    } catch {
        return fallback
    }
}

function responseFilename(response, fallback) {
    const disposition = response.headers?.['content-disposition'] || ''
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    if (utf8Match) return decodeURIComponent(utf8Match[1])
    const match = disposition.match(/filename="?([^";]+)"?/i)
    return match ? match[1] : fallback
}

function saveBlob(blob, filename) {
    const url = window.URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.URL.revokeObjectURL(url)
}

export async function downloadDataCsv(recordType, params = {}) {
    try {
        const response = await http.get(`/api/data/export/${encodeURIComponent(recordType)}`, {
            params,
            rawResponse: true,
            responseType: 'blob',
            timeout: 300000,
        })
        saveBlob(response.data, responseFilename(response, `${recordType}-records.csv`))
        return { ok: true }
    } catch (err) {
        if (err.response?.data instanceof Blob) {
            err.message = await readBlobError(err.response.data, err.message || '导出失败')
        }
        throw err
    }
}
