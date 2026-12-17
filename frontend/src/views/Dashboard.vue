<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>仪表盘</h2>
        <p class="page-description">设备连接与收发动态，一目了然。</p>
      </div>
      <router-link class="overview-link" to="/sms">查看短信记录 <span>↗</span></router-link>
    </div>
    <div class="stats-grid" v-loading="loading">
      <div v-for="card in statCards" :key="card.key" class="stat-card" :class="card.key">
        <div>
          <div class="stat-label">{{ card.label }}</div>
          <div class="stat-value">{{ stats[card.key].toLocaleString() }}</div>
          <div class="stat-caption">{{ card.caption }}</div>
        </div>
        <div class="stat-icon" :class="card.key">
          <el-icon :size="23"><component :is="card.icon" /></el-icon>
        </div>
      </div>
    </div>
    <div class="overview-grid">
      <section class="content-card">
        <div class="section-heading">
          <div>
            <h3>设备基础信息</h3>
            <p class="section-kicker">{{ dashboardDevices.length }} / {{ stats.devices }} 台设备</p>
          </div>
          <router-link to="/devices" class="text-small">查看全部 ↗</router-link>
        </div>
        <div class="overview-devices" v-loading="loading">
          <button
            v-for="dev in dashboardDevices"
            :key="dev.device_id"
            class="overview-device text-button"
            @click="detailDevice = dev"
          >
            <div class="overview-device-top">
              <DeviceIdentity :device="dev" /><span
                class="online-status"
                :class="{ 'is-online': dev.is_online }"
                >{{ dev.is_online ? '在线' : '离线' }}</span
              >
            </div>
            <div class="overview-device-bottom">
              <span>{{ formatSimSlot(dev.sim_id) }} · {{ dev.msisdn || '号码待上报' }}</span
              ><span
                >{{ dev.network || '—' }} · {{ dev.carrier_name || dev.carrier_code || '—' }}</span
              >
            </div>
          </button>
          <el-empty
            v-if="!loading && !dashboardDevices.length"
            description="暂无设备数据"
            :image-size="70"
          />
        </div>
      </section>
      <section class="content-card">
        <div class="section-heading">
          <div>
            <h3>最近短信</h3>
            <p class="section-kicker">最近 {{ recentSMS.length }} 条收发记录</p>
          </div>
          <router-link to="/sms" class="text-small">查看全部 ↗</router-link>
        </div>
        <div class="overview-messages" v-loading="loading">
          <button
            v-for="(sms, index) in recentSMS"
            :key="sms.id || sms.message_id || index"
            class="overview-message text-button"
            @click="detailSMS = sms"
          >
            <div class="message-heading">
              <div class="message-parties">
                <span class="message-party">
                  <span class="message-party-label">发送方</span>
                  <span class="message-number">{{ sms.sender || '—' }}</span>
                </span>
                <span class="message-party">
                  <span class="message-party-label">接收方</span>
                  <span class="message-number">{{ sms.receiver || '—' }}</span>
                </span>
              </div>
              <StatusBadge :status="sms.status" />
            </div>
            <p class="message-preview">{{ sms.content || '—' }}</p>
            <div class="record-meta">
              <span>{{ getDeviceAlias(sms.device_id) || sms.device_id }}</span
              ><span>{{ formatTime(sms.created_at) }}</span>
            </div>
          </button>
          <el-empty
            v-if="!loading && !recentSMS.length"
            description="暂无短信记录"
            :image-size="70"
          />
        </div>
      </section>
    </div>
    <DeviceDetails
      :model-value="Boolean(detailDevice)"
      :device="detailDevice"
      @update:model-value="!$event && (detailDevice = null)"
    />
    <SmsDetails
      :model-value="Boolean(detailSMS)"
      :record="detailSMS"
      :alias="getDeviceAlias(detailSMS?.device_id)"
      @update:model-value="!$event && (detailSMS = null)"
    />
  </div>
</template>
<script setup>
import { computed, ref } from 'vue'
import { Monitor, ChatLineSquare, Operation } from '@element-plus/icons-vue'
import { getDashboardSummary } from '../api'
import { useDevices } from '../composables/useDevices'
import { usePageData } from '../composables/usePageData.js'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import DeviceDetails from '../components/DeviceDetails.vue'
import SmsDetails from '../components/SmsDetails.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { formatSimSlot, formatTime } from '../utils/format'
const stats = ref({ devices: 0, sms: 0, commands: 0 })
const devices = ref([])
const recentSMS = ref([])
const detailDevice = ref(null)
const detailSMS = ref(null)
const { getDeviceAlias, refreshDevices } = useDevices()
const statCards = [
  { key: 'devices', label: '设备数', caption: '已接入工作台', icon: Monitor },
  { key: 'sms', label: '短信数', caption: '累计收发记录', icon: ChatLineSquare },
  { key: 'commands', label: '命令数', caption: '累计下发记录', icon: Operation },
]
const dashboardDevices = computed(() =>
  [...devices.value]
    .sort((a, b) => {
      const online = Number(Boolean(b.is_online)) - Number(Boolean(a.is_online))
      return online || String(a.device_id || '').localeCompare(String(b.device_id || ''))
    })
    .slice(0, 20)
)
const { loading } = usePageData(
  async () => {
    const [data] = await Promise.all([getDashboardSummary(), refreshDevices()])
    return data
  },
  {
    onData(data) {
      stats.value = {
        devices: Number(data.stats?.devices || 0),
        sms: Number(data.stats?.sms || 0),
        commands: Number(data.stats?.commands || 0),
      }
      devices.value = data.devices || []
      recentSMS.value = data.recent_sms || []
    },
  }
)
</script>
<style scoped>
.overview-link {
  display: inline-flex;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  padding: 7px 14px;
  border-radius: 999px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  box-shadow: var(--shadow-sm);
  transition: border-color 0.15s ease;
}
.overview-link:hover {
  border-color: var(--el-color-primary-light-5);
}
.overview-link span {
  font-size: 14px;
}
/* 统计卡：左侧强调条 + 角落柔光，三项各取一色。 */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 20px;
  min-height: 128px;
}
.stat-card {
  --stat-accent: #0e7c74;
  --stat-soft: #e3f2ef;
  position: relative;
  overflow: hidden;
  padding: 22px 24px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.stat-card.sms {
  --stat-accent: #3d6fb6;
  --stat-soft: #e9f0fa;
}
.stat-card.commands {
  --stat-accent: #b0741b;
  --stat-soft: #f8efe1;
}
.stat-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 18px;
  bottom: 18px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--stat-accent);
}
.stat-card::after {
  content: '';
  position: absolute;
  right: -50px;
  bottom: -70px;
  width: 180px;
  height: 180px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--stat-soft) 0%, transparent 70%);
  pointer-events: none;
}
.stat-label {
  font-size: 13px;
  color: var(--color-muted);
}
.stat-value {
  font-size: 32px;
  line-height: 1.25;
  font-weight: 700;
  letter-spacing: -1px;
  font-variant-numeric: tabular-nums;
  margin: 10px 0 6px;
  color: var(--color-ink);
}
.stat-caption {
  font-size: 12px;
  color: #8a9d98;
}
.stat-icon {
  position: relative;
  z-index: 1;
  width: 42px;
  height: 42px;
  flex-shrink: 0;
  border-radius: 12px;
  background: var(--stat-soft);
  color: var(--stat-accent);
  display: grid;
  place-items: center;
}
.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 5fr) minmax(0, 7fr);
  gap: 20px;
  align-items: start;
}
.overview-grid .content-card {
  margin-bottom: 0;
}
.overview-devices,
.overview-messages {
  max-height: 620px;
  overflow-y: auto;
  min-height: 160px;
  padding-top: 6px;
}
/* 列表行：悬停浅底，行间细分隔。 */
.overview-device,
.overview-message {
  display: block;
  width: 100%;
  padding: 14px 12px;
  border-radius: var(--radius-md);
  transition: background 0.15s ease;
}
.overview-device + .overview-device,
.overview-message + .overview-message {
  box-shadow: inset 0 1px 0 #eef3f1;
}
.overview-device:hover,
.overview-message:hover {
  background: var(--color-subtle);
  box-shadow: none;
}
.overview-device.text-button:hover,
.overview-message.text-button:hover {
  color: inherit;
}
.overview-device-top,
.message-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.overview-device-bottom {
  color: var(--color-muted);
  font-size: 12px;
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
}
.overview-message .message-preview {
  margin-top: 10px;
  color: #3d5550;
}
.message-parties {
  display: grid;
  gap: 4px;
  flex: 1;
  min-width: 0;
}
.message-party {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
}
.message-party-label {
  color: var(--color-muted);
  font-size: 12px;
  font-weight: 400;
}
.message-number {
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.message-heading > .status-badge {
  flex-shrink: 0;
}
.overview-message .record-meta {
  justify-content: space-between;
  font-size: 11px;
}
@media (max-width: 1199px) {
  .overview-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .overview-devices {
    max-height: 360px;
  }
  .stat-card {
    padding: 20px;
  }
}
@media (max-width: 767px) {
  .stats-grid {
    gap: 8px;
    margin-bottom: 16px;
    min-height: 96px;
  }
  .stat-card {
    padding: 14px 12px;
    display: block;
    border-radius: var(--radius-md);
  }
  .stat-card::before {
    top: 12px;
    bottom: 12px;
  }
  .stat-icon,
  .stat-caption {
    display: none;
  }
  .stat-label {
    font-size: 11px;
  }
  .stat-value {
    font-size: 24px;
    margin: 4px 0 0;
  }
  .overview-link {
    display: none;
  }
  .overview-grid {
    gap: 16px;
  }
  .overview-device,
  .overview-message {
    padding: 14px 4px;
  }
}
</style>
