<template>
  <div class="app-container" :class="{ collapsed: isCollapse }">
    <div v-if="mobileMenuOpen" class="mobile-overlay" @click="mobileMenuOpen = false" />
    <aside
      class="app-aside"
      :class="{ 'mobile-open': mobileMenuOpen }"
      aria-label="主导航"
      :inert="isMobile && !mobileMenuOpen"
    >
      <router-link to="/dashboard" class="logo-bar" @click="mobileMenuOpen = false">
        <span class="logo-mark"
          ><el-icon :size="23"><Message /></el-icon
        ></span>
        <span v-if="!isCollapse || isMobile" class="logo-text"
          >SMS Cluster<small>设备与短信工作台</small></span
        >
      </router-link>
      <div class="nav-caption">{{ isCollapse && !isMobile ? '导航' : '工作空间' }}</div>
      <nav class="side-menu">
        <router-link
          v-for="item in menuItems"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :title="item.meta.title"
          @click="mobileMenuOpen = false"
        >
          <el-icon :size="20"><component :is="menuIcons[item.meta.icon]" /></el-icon>
          <span v-if="!isCollapse || isMobile">{{ item.meta.title }}</span>
        </router-link>
      </nav>
      <div class="aside-footer">
        <span v-if="!isCollapse || isMobile" class="text-small muted">短信管理平台</span>
        <button
          class="collapse-btn"
          :aria-label="isCollapse ? '展开导航' : '折叠导航'"
          :aria-expanded="!isCollapse"
          @click="isCollapse = !isCollapse"
        >
          <el-icon :size="18"><Expand v-if="isCollapse" /><Fold v-else /></el-icon>
        </button>
      </div>
    </aside>

    <div class="workspace">
      <header class="app-header">
        <div class="header-left">
          <el-button
            v-if="isMobile"
            text
            circle
            aria-label="打开导航"
            :aria-expanded="mobileMenuOpen"
            @click="mobileMenuOpen = !mobileMenuOpen"
          >
            <el-icon :size="21"><Fold v-if="mobileMenuOpen" /><Expand v-else /></el-icon>
          </el-button>
          <span class="header-context">工作空间</span><span class="header-slash">/</span>
          <span class="header-current">{{ route.meta.title }}</span>
        </div>
        <div class="header-right">
          <el-button
            v-if="unreadCount"
            text
            circle
            class="sms-alert-button"
            :aria-label="`${unreadCount} 条新短信，点击查看`"
            :title="`${unreadCount} 条新短信，点击查看`"
            @click="openNewSms"
          >
            <el-icon :size="19"><ChatLineSquare /></el-icon>
            <span class="sms-alert-count">{{ unreadCount > 99 ? '99+' : unreadCount }}</span>
          </el-button>
          <el-tag
            :type="mqttConnected ? 'success' : 'danger'"
            size="small"
            effect="light"
            class="mqtt-tag"
          >
            <span class="mqtt-dot" />MQTT {{ mqttConnected ? '已连接' : '离线' }}
          </el-tag>
          <el-button
            text
            circle
            :disabled="refreshing || pageRefreshing"
            aria-label="刷新当前页面"
            title="刷新当前页面"
            @click="refreshAll"
          >
            <el-icon :size="18" :class="{ spinning: refreshing || pageRefreshing }"
              ><Refresh
            /></el-icon>
          </el-button>
          <el-button text size="small" @click="handleLogout">退出</el-button>
        </div>
      </header>
      <main class="app-main">
        <div v-if="pageError" class="refresh-error" role="alert">
          <span>刷新失败：{{ pageError }}</span
          ><el-button text type="primary" @click="refreshAll">重试</el-button>
        </div>
        <router-view />
        <div v-if="updatedAt" class="update-note">最后更新 {{ updatedAt }}</div>
      </main>
    </div>
  </div>
</template>
<script setup>
import { computed, onMounted, onUnmounted, provide, ref, shallowRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getHealth, getSMSUpdates, clearToken } from '../api'
import { ElNotification } from 'element-plus'
import 'element-plus/es/components/notification/style/css'
import { useSmsAlerts } from '../composables/useSmsAlerts.js'
import {
  Bell,
  ChatLineSquare,
  Clock,
  Monitor,
  Odometer,
  Operation,
  Message,
  Fold,
  Expand,
  Refresh,
} from '@element-plus/icons-vue'
import { formatTime } from '../utils/format'
const route = useRoute()
const router = useRouter()
let smsNotification = null
function closeSmsNotification() {
  smsNotification?.close()
  smsNotification = null
}
const { unreadCount, refresh: refreshSmsAlerts, acknowledge, latestId } = useSmsAlerts(getSMSUpdates, {
  onNew(count) {
    closeSmsNotification()
    smsNotification = ElNotification({
      title: '收到新短信',
      message: `有 ${count} 条新短信待查看，点击打开短信记录。`,
      type: 'info',
      duration: 6000,
      offset: 72,
      customClass: 'sms-arrival-notification',
      onClick: openNewSms,
    })
  },
  onClear: closeSmsNotification,
})
provide('acknowledgeSmsAlerts', acknowledge)
function openNewSms() {
  if (route.path === '/sms' && route.query.new_sms === String(latestId())) {
    return pageState.value?.load()
  }
  return router.push({ path: '/sms', query: { new_sms: String(latestId()) } })
}
const isCollapse = ref(false)
const isMobile = ref(window.innerWidth < 768)
const mobileMenuOpen = ref(false)
const refreshing = ref(false)
const healthData = ref({ mqtt: { connected: false } })
const pageState = shallowRef(null)
let healthTimer = null
let healthInFlight = null
let disposed = false
const mqttConnected = computed(() => Boolean(healthData.value?.mqtt?.connected))
const pageRefreshing = computed(() => pageState.value?.refreshing.value || false)
const pageError = computed(() => pageState.value?.error.value || '')
const updatedAt = computed(() =>
  pageState.value?.lastUpdated.value
    ? formatTime(pageState.value.lastUpdated.value.toISOString())
    : ''
)
const menuItems = computed(() =>
  router
    .getRoutes()
    .filter((item) => item.meta?.menu)
    .sort((a, b) => a.meta.order - b.meta.order)
)
const menuIcons = { Bell, ChatLineSquare, Clock, Monitor, Odometer, Operation }
provide('healthData', healthData)
provide('registerPageRefresh', (state) => {
  pageState.value = state
  return () => {
    if (pageState.value === state) pageState.value = null
  }
})
function checkMobile() {
  isMobile.value = window.innerWidth < 768
  if (!isMobile.value) mobileMenuOpen.value = false
}
function closeMenu(event) {
  if (event.key === 'Escape') mobileMenuOpen.value = false
}
async function refreshHealth() {
  if (healthInFlight) return healthInFlight
  healthInFlight = getHealth()
  try {
    const data = await healthInFlight
    if (!disposed) healthData.value = data
  } catch {
    if (!disposed) healthData.value = { mqtt: { connected: false } }
  } finally {
    healthInFlight = null
  }
}
async function refreshAll() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await Promise.all([refreshHealth(), refreshSmsAlerts(), pageState.value?.load()])
  } finally {
    if (!disposed) refreshing.value = false
  }
}
function handleLogout() {
  clearToken()
  router.push('/login')
}
onMounted(() => {
  window.addEventListener('resize', checkMobile)
  window.addEventListener('keydown', closeMenu)
  refreshHealth()
  healthTimer = window.setInterval(refreshHealth, 10000)
})
onUnmounted(() => {
  disposed = true
  window.removeEventListener('resize', checkMobile)
  window.removeEventListener('keydown', closeMenu)
  if (healthTimer !== null) window.clearInterval(healthTimer)
})
</script>
<style scoped>
.app-container {
  --aside-width: 232px;
  min-height: 100dvh;
}
.app-container.collapsed {
  --aside-width: 72px;
}
/* 侧栏：白底细渐变，激活项左侧主色指示条。 */
.app-aside {
  width: var(--aside-width);
  position: fixed;
  inset: 0 auto 0 0;
  background: linear-gradient(180deg, #ffffff 0%, #f8fbfa 100%);
  border-right: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  z-index: 30;
  overflow: hidden;
  transition: width 0.2s ease;
}
.logo-bar {
  height: 72px;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 20px;
  color: var(--color-ink);
  white-space: nowrap;
}
.logo-mark {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, #14968c 0%, #0b635d 100%);
  border-radius: 10px;
  color: #fff;
  box-shadow:
    0 6px 16px -6px rgba(14, 124, 116, 0.6),
    inset 0 1px 0 rgba(255, 255, 255, 0.25);
}
.logo-text {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.3px;
  line-height: 1.35;
}
.logo-text small {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  font-weight: 400;
  color: var(--color-muted);
  letter-spacing: 0.5px;
}
.nav-caption {
  font-size: 11px;
  font-weight: 600;
  color: #8fa29c;
  letter-spacing: 1px;
  padding: 14px 24px 8px;
  white-space: nowrap;
}
.side-menu {
  padding: 0 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.nav-item {
  position: relative;
  display: flex;
  gap: 12px;
  align-items: center;
  min-height: 40px;
  padding: 0 12px;
  border-radius: var(--radius-sm);
  color: #556b66;
  white-space: nowrap;
  transition:
    background 0.15s ease,
    color 0.15s ease;
}
.nav-item:hover {
  background: #eff5f3;
  color: var(--color-ink);
}
.nav-item.router-link-active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 600;
}
.nav-item.router-link-active::before {
  content: '';
  position: absolute;
  left: -12px;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--color-primary);
}
.aside-footer {
  margin-top: auto;
  padding: 14px 20px;
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  border-top: 1px solid var(--color-border);
}
.collapse-btn {
  width: 30px;
  height: 30px;
  background: transparent;
  border: 0;
  border-radius: var(--radius-sm);
  color: var(--color-muted);
  display: grid;
  place-items: center;
}
.collapse-btn:hover {
  background: #eff5f3;
  color: var(--color-ink);
}
.workspace {
  margin-left: var(--aside-width);
  min-width: 0;
  transition: margin-left 0.2s ease;
}
/* 头部：半透明磨砂，面包屑与状态区。 */
.app-header {
  height: 60px;
  background: rgba(255, 255, 255, 0.78);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 32px;
  position: sticky;
  top: 0;
  z-index: 20;
  backdrop-filter: saturate(180%) blur(12px);
  -webkit-backdrop-filter: saturate(180%) blur(12px);
}
.header-left,
.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.header-context,
.header-slash {
  color: #8fa29c;
  font-size: 13px;
}
.header-current {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-ink);
  white-space: nowrap;
}
.header-right .el-button + .el-button {
  margin-left: 0;
}
.mqtt-tag {
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  padding: 12px 10px;
}
.mqtt-tag.el-tag--success {
  border-color: #cbe8d9;
}
.mqtt-tag.el-tag--danger {
  border-color: #f2d0ce;
}
.sms-alert-button {
  position: relative;
  flex-shrink: 0;
  color: var(--color-primary);
  background: var(--color-primary-soft);
}
.sms-alert-count {
  position: absolute;
  top: -4px;
  right: -6px;
  padding: 1px 5px;
  min-width: 18px;
  border-radius: 9px;
  background: #c2453f;
  color: #fff;
  font-size: 10px;
  font-weight: 600;
  line-height: 14px;
  box-shadow: 0 0 0 2px #fff;
}
.mqtt-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  margin-right: 6px;
  vertical-align: 1px;
}
.el-tag--success .mqtt-dot {
  animation: pulse 2.4s ease-in-out infinite;
}
.app-main {
  padding: 28px 32px 24px;
  max-width: 1800px;
  margin: 0 auto;
  min-width: 0;
}
.update-note {
  text-align: right;
  font-size: 11px;
  color: #8fa29c;
  margin-top: 16px;
  font-variant-numeric: tabular-nums;
}
.refresh-error {
  padding: 10px 14px;
  border: 1px solid #efd9b7;
  border-left: 3px solid var(--el-color-warning);
  border-radius: var(--radius-md);
  background: #fffaf0;
  margin-bottom: 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  overflow-wrap: anywhere;
}
.mobile-overlay {
  position: fixed;
  inset: 0;
  background: rgba(16, 48, 44, 0.32);
  backdrop-filter: blur(2px);
  z-index: 25;
}
.spinning {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 rgba(31, 138, 91, 0.35);
  }
  50% {
    box-shadow: 0 0 0 4px rgba(31, 138, 91, 0);
  }
}
/* 桌面折叠态：图标居中，仅在非手机宽度生效。 */
@media (min-width: 768px) {
  .collapsed .logo-bar {
    padding: 0 18px;
  }
  .collapsed .nav-caption {
    padding: 14px 0 8px;
    text-align: center;
  }
  .collapsed .nav-item {
    justify-content: center;
    padding: 0;
  }
  .collapsed .aside-footer {
    justify-content: center;
    padding: 14px 0;
  }
}
@media (min-width: 768px) and (max-width: 1199px) {
  .app-container {
    --aside-width: 208px;
  }
  .logo-bar {
    padding: 0 16px;
  }
  .app-main {
    padding: 24px 20px;
  }
  .app-header {
    padding: 0 20px;
  }
}
@media (max-width: 767px) {
  .workspace {
    margin-left: 0;
  }
  .app-aside {
    width: 248px;
    transform: translateX(-100%);
    transition: transform 0.22s ease;
  }
  .app-aside.mobile-open {
    transform: translateX(0);
    box-shadow: 24px 0 48px -24px rgba(16, 48, 44, 0.35);
  }
  .app-header {
    height: 56px;
    padding: 0 12px;
    gap: 8px;
  }
  .header-context,
  .header-slash {
    display: none;
  }
  .header-left,
  .header-right {
    gap: 5px;
  }
  .header-current {
    font-size: 13px;
  }
  .app-main {
    padding: 20px 16px 16px;
  }
  .collapse-btn {
    display: none;
  }
  .mqtt-tag {
    padding: 11px 7px;
    font-size: 10px;
  }
}
</style>
