import { onMounted, onUnmounted, ref, watch } from 'vue'
import { useAutoRefresh } from './useAutoRefresh.js'

const STORAGE_KEY = 'sms_cluster_alerts'
const validId = (value) => Number.isSafeInteger(value) && value >= 0

// 提醒属于当前标签页；只保存游标和数量，不保存短信正文。
export function useSmsAlerts(fetcher, { onNew, onClear } = {}) {
  const unreadCount = ref(0)
  let readCursor = null
  let seenCursor = 0
  let disposed = false
  let inFlight = null
  const originalTitle = document.title
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(STORAGE_KEY))
    if (saved && validId(saved.readCursor) && validId(saved.seenCursor)
      && saved.seenCursor >= saved.readCursor && validId(saved.unreadCount)) {
      readCursor = saved.readCursor
      seenCursor = saved.seenCursor
      unreadCount.value = saved.unreadCount
    }
  } catch { /* 禁用存储时仍提供本次页面的提醒。 */ }

  function persist() {
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
        readCursor, seenCursor, unreadCount: unreadCount.value,
      }))
    } catch { /* 存储不可用不影响收件检查。 */ }
  }

  watch(unreadCount, (count) => {
    document.title = count ? `(${count} 条新短信) ${originalTitle}` : originalTitle
  }, { immediate: true, flush: 'sync' })

  async function refresh() {
    if (disposed) return
    if (inFlight) return inFlight
    const requestedCursor = readCursor
    inFlight = (async () => {
      try {
        const data = await fetcher(requestedCursor)
        // 查看短信期间完成的旧请求不能重新增加已清除的提醒。
        if (disposed || requestedCursor !== readCursor) return
        if (!validId(data?.latest_id) || !validId(data?.new_count)) return
        if (readCursor === null) {
          readCursor = data.latest_id
          seenCursor = data.latest_id
          persist()
          return
        }
        const hasNew = data.latest_id > seenCursor
        seenCursor = Math.max(seenCursor, data.latest_id)
        unreadCount.value = data.new_count
        persist()
        if (hasNew && data.new_count > 0) onNew?.(data.new_count)
      } catch {
        // 网络恢复后从原游标继续查询，不丢弃未查看提醒，也不反复弹出错误。
      } finally {
        inFlight = null
      }
    })()
    return inFlight
  }

  function acknowledge(upToId) {
    if (disposed || readCursor === null || !validId(upToId) || upToId <= readCursor) return
    readCursor = Math.min(upToId, seenCursor)
    if (readCursor === seenCursor) {
      unreadCount.value = 0
      onClear?.()
    }
    persist()
    void refresh()
  }

  function checkVisible() {
    if (document.visibilityState === 'visible') void refresh()
  }
  const { startAutoRefresh, stopAutoRefresh } = useAutoRefresh(refresh, 5000)
  onMounted(() => {
    startAutoRefresh()
    document.addEventListener('visibilitychange', checkVisible)
  })
  onUnmounted(() => {
    disposed = true
    stopAutoRefresh()
    document.removeEventListener('visibilitychange', checkVisible)
    document.title = originalTitle
    onClear?.()
    try { window.sessionStorage.removeItem(STORAGE_KEY) } catch { /* 存储可能被禁用。 */ }
  })
  return { unreadCount, refresh, acknowledge, latestId: () => seenCursor }
}
