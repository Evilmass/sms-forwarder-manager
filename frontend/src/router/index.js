import { createRouter, createWebHashHistory } from 'vue-router'
import { isAuthenticated, verifyToken } from '../api'
import AppLayout from '../components/AppLayout.vue'

const routes = [
    {
        path: '/login',
        name: 'Login',
        component: () => import('../views/Login.vue'),
        meta: { title: '登录', public: true },
    },
    {
        path: '/',
        component: AppLayout,
        redirect: '/dashboard',
        children: [
            {
                path: 'dashboard',
                name: 'Dashboard',
                component: () => import('../views/Dashboard.vue'),
                meta: { title: '仪表盘', icon: 'Odometer', menu: true, order: 10 },
            },
            {
                path: 'devices',
                name: 'Devices',
                component: () => import('../views/Devices.vue'),
                meta: { title: '设备管理', icon: 'Monitor', menu: true, order: 20 },
            },
            {
                path: 'sim-cards',
                name: 'SimCards',
                component: () => import('../views/SimCards.vue'),
                meta: { title: 'SIM 档案', icon: 'Monitor', menu: true, order: 25 },
            },
            {
                path: 'sms',
                name: 'SMS',
                component: () => import('../views/SMS.vue'),
                meta: { title: '短信记录', icon: 'ChatLineSquare', menu: true, order: 30 },
            },
            {
                path: 'scheduled-sms',
                name: 'ScheduledSMS',
                component: () => import('../views/ScheduledSMS.vue'),
                meta: { title: '定时短信', icon: 'Clock', menu: true, order: 50 },
            },
            {
                path: 'notifications',
                name: 'Notifications',
                component: () => import('../views/Notifications.vue'),
                meta: { title: '通知渠道', icon: 'Bell', menu: true, order: 60 },
            },
            {
                path: 'commands',
                name: 'Commands',
                component: () => import('../views/Commands.vue'),
                meta: { title: '命令中心', icon: 'Operation', menu: true, order: 70 },
            },
        ],
    },
]

const router = createRouter({
    history: createWebHashHistory(),
    routes,
})

// 路由守卫：未登录跳转到登录页
let authBypassVerified = false

async function canAccessWithoutLogin() {
    if (isAuthenticated() || authBypassVerified) {
        return true
    }

    try {
        await verifyToken({ skipAuthRedirect: true })
        authBypassVerified = true
        return true
    } catch {
        authBypassVerified = false
        return false
    }
}

// Route guard: when backend auth is disabled, /api/auth/verify succeeds without a token.
router.beforeEach(async (to, from, next) => {
    if (to.meta.public) {
        if (to.path === '/login' && await canAccessWithoutLogin()) {
            next({ path: '/dashboard', replace: true })
            return
        }
        next()
        return
    }

    if (!await canAccessWithoutLogin()) {
        next({ path: '/login', query: { redirect: to.fullPath } })
        return
    }

    next()
})

export default router
