import { useAutoRefresh } from '../composables/useAutoRefresh.js'

export function commandOutcome(row) {
    const status = row?.status || (row?.published === false ? 'publish_failed' : 'published')
    const labels = {
        queued: '等待下发', published: '已下发，等待设备回执', processing: '设备执行中',
        succeeded: '执行成功', failed: '执行失败', publish_failed: '下发失败', unknown: '结果不确定',
    }
    const rebootAcknowledged = row?.command === 'reboot' && status === 'succeeded'
    return {
        status, label: rebootAcknowledged ? '设备已确认重启命令，请等待重新上线' : labels[status] || status,
        terminal: ['succeeded', 'failed', 'publish_failed', 'unknown'].includes(status),
        type: rebootAcknowledged ? 'info' : status === 'succeeded' ? 'success' : ['failed', 'publish_failed'].includes(status) ? 'error' : status === 'unknown' ? 'warning' : 'info',
    }
}

// 发布与执行结果分开反馈；只查询既有 command_id，超时绝不重新发送命令。
export function createCommandTracker(fetchCommand, notify, { intervalMs = 2000, timeoutMs = 120000 } = {}) {
    const pending = new Map()
    let stopped = false
    function report(row) {
        const result = commandOutcome(row)
        notify({ ...result, command_id: row.command_id, message: `${result.label} (${row.command_id})${row.error ? ': ' + row.error : ''}` })
        return result
    }
    const refresh = useAutoRefresh(async () => {
        for (const [id, entry] of pending) {
            let row
            try { row = await fetchCommand(id) } catch { /* 网络恢复后继续查询同一命令 */ }
            if (stopped) return
            if (Date.now() - entry.started >= timeoutMs && !commandOutcome(row).terminal) {
                row = { command_id: id, status: 'unknown', error: '尚未收到设备回执' }
            }
            if (row && commandOutcome(row).terminal) {
                pending.delete(id)
                report(row)
            }
        }
        if (!pending.size) refresh.stopAutoRefresh()
    }, intervalMs)
    return {
        track(row) {
            if (stopped || !row?.command_id) return
            if (pending.has(row.command_id)) return
            if (report(row).terminal) return
            const wasEmpty = !pending.size
            pending.set(row.command_id, { started: Date.now() })
            if (wasEmpty) refresh.startAutoRefresh()
        },
        stop() {
            stopped = true
            pending.clear()
            refresh.stopAutoRefresh()
        },
    }
}
