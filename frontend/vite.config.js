import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
    const env = loadEnv(mode, process.cwd(), '')
    const base = env.VITE_BASE_PATH || '/'

    return {
        plugins: [vue()],
        base,
        server: {
            port: 5173,
            proxy: {
                '/api': {
                    target: 'http://127.0.0.1:8008',
                    changeOrigin: true,
                },
                '/health': {
                    target: 'http://127.0.0.1:8008',
                    changeOrigin: true,
                },
            },
        },
        build: {
            outDir: 'dist',
            assetsDir: 'assets',
        },
    }
})
