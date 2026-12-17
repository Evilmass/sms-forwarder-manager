import { ref } from 'vue'
import { usePageData } from './usePageData.js'
import { useDevices } from './useDevices'

export const LIST_PAGE_SIZES = [10, 20, 50, 100]

export function buildListParams(filters, page, pageSize) {
  const params = { page, page_size: pageSize }
  Object.entries(filters || {}).forEach(([key, value]) => {
    if (key === 'timeRange') {
      if (Array.isArray(value) && value.length === 2) {
        params.start_time = value[0]
        params.end_time = value[1]
      }
      return
    }
    if (value === null || value === undefined || value === '') return
    params[key] = value
  })
  return params
}

export function usePagedList({
  fetcher,
  filters,
  buildParams = buildListParams,
  initialPageSize = 10,
  intervalMs = 10000,
  autoRefresh = true,
  loadDevices = false,
  onLoaded = null,
  paused,
} = {}) {
  if (typeof fetcher !== 'function') throw new Error('usePagedList requires a fetcher function')
  if (!filters || typeof filters !== 'object')
    throw new Error('usePagedList requires a reactive filters object')
  const items = ref([])
  const currentPage = ref(1)
  const pageSize = ref(initialPageSize)
  const total = ref(0)
  const copyFilters = (value) =>
    Object.fromEntries(
      Object.entries(value).map(([key, item]) => [key, Array.isArray(item) ? [...item] : item])
    )
  const defaults = copyFilters(filters)
  const appliedFilters = ref(copyFilters(filters))
  const devicesApi = loadDevices ? useDevices() : null
  const state = usePageData(
    async () => {
      const requests = [
        fetcher(buildParams(appliedFilters.value, currentPage.value, pageSize.value)),
      ]
      if (devicesApi) requests.push(devicesApi.refreshDevices())
      const [response] = await Promise.all(requests)
      return response
    },
    {
      autoRefresh,
      intervalMs,
      paused,
      onData(response) {
        items.value = response?.items || []
        total.value = Number(response?.total || 0)
        onLoaded?.(response)
      },
    }
  )
  function applyFilters() {
    appliedFilters.value = copyFilters(filters)
    currentPage.value = 1
    return state.load()
  }
  function changeSize() {
    currentPage.value = 1
    return state.load()
  }
  function resetFilters() {
    Object.assign(filters, copyFilters(defaults))
    return applyFilters()
  }
  return {
    items,
    currentPage,
    pageSize,
    total,
    appliedFilters,
    ...state,
    pageSizes: LIST_PAGE_SIZES,
    devices: devicesApi?.devices,
    getDeviceAlias: devicesApi?.getDeviceAlias,
    applyFilters,
    changePage: state.load,
    changeSize,
    resetFilters,
  }
}
