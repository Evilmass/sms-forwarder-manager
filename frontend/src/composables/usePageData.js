import { inject, onMounted, onUnmounted, ref } from 'vue'
import { useAutoRefresh } from './useAutoRefresh.js'

// 页面数据生命周期：首次占位、后续静默刷新、竞态保护和头部刷新注册。
export function usePageData(
  fetcher,
  { onData, autoRefresh = true, intervalMs = 10000, paused = () => false } = {}
) {
  const loading = ref(true)
  const refreshing = ref(false)
  const error = ref('')
  const lastUpdated = ref(null)
  const register = inject('registerPageRefresh', null)
  let generation = 0
  let disposed = false
  let loaded = false

  async function load() {
    if (disposed) return
    const request = ++generation
    loading.value = !loaded
    refreshing.value = true
    try {
      const data = await fetcher()
      if (disposed || request !== generation) return
      onData?.(data)
      loaded = true
      error.value = ''
      lastUpdated.value = new Date()
    } catch (err) {
      if (!disposed && request === generation) error.value = err.message || '请求失败'
    } finally {
      if (!disposed && request === generation) {
        loading.value = false
        refreshing.value = false
      }
    }
  }

  const { startAutoRefresh, stopAutoRefresh } = useAutoRefresh(() => {
    if (!paused()) return load()
  }, intervalMs)
  let unregister
  onMounted(() => {
    unregister = register?.({ load, loading, refreshing, error, lastUpdated })
    if (autoRefresh) startAutoRefresh()
    else void load()
  })
  onUnmounted(() => {
    disposed = true
    generation++
    stopAutoRefresh()
    unregister?.()
  })
  return { load, loading, refreshing, error, lastUpdated }
}
