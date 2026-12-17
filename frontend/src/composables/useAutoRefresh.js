export function useAutoRefresh(callback, intervalMs = 10000) {
    let timer = null
    let active = false
    let generation = 0

    async function run(currentGeneration) {
        if (!active || currentGeneration !== generation) return
        try {
            await callback()
        } catch {
            // 页面加载函数负责呈现错误；轮询仍继续。
        } finally {
            if (active && currentGeneration === generation) {
                timer = window.setTimeout(() => run(currentGeneration), intervalMs)
            }
        }
    }

    function startAutoRefresh() {
        stopAutoRefresh()
        active = true
        generation += 1
        void run(generation)
    }

    function stopAutoRefresh() {
        active = false
        generation += 1
        if (timer !== null) {
            window.clearTimeout(timer)
            timer = null
        }
    }

    return {
        startAutoRefresh,
        stopAutoRefresh,
    }
}
