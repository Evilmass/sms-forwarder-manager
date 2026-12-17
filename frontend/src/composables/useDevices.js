import { ref } from 'vue'
import { getDevices } from '../api'

const devices = ref([])
let loadingPromise = null
let loadedAt = 0
const CACHE_TTL_MS = 10000
const DEVICE_CACHE_PAGE_SIZE = 200

export function useDevices() {
    async function refreshDevices(force = false) {
        const now = Date.now()
        if (!force && loadedAt && now - loadedAt < CACHE_TTL_MS) {
            return devices.value
        }
        if (loadingPromise) {
            return loadingPromise
        }
        loadingPromise = (async () => {
            const allDevices = []
            let page = 1
            let total = 0
            do {
                const response = await getDevices({
                    page,
                    page_size: DEVICE_CACHE_PAGE_SIZE,
                    lightweight: true,
                })
                const pageItems = response.items || []
                allDevices.push(...pageItems)
                total = Number(response.total || allDevices.length)
                if (!pageItems.length) break
                page += 1
            } while (allDevices.length < total)

            devices.value = allDevices
            loadedAt = Date.now()
            return devices.value
        })().finally(() => {
            loadingPromise = null
        })
        return loadingPromise
    }

    function getDeviceAlias(deviceId) {
        if (!deviceId) return null
        const item = devices.value.find(d => d.device_id === deviceId)
        return item?.alias || null
    }

    return {
        devices,
        refreshDevices,
        getDeviceAlias,
    }
}
