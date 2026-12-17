<template>
  <DetailDrawer
    :model-value="modelValue"
    title="短信详情"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <template v-if="record">
      <div class="detail-heading">
        <DeviceIdentity :device-id="record.device_id" :alias="alias" /><StatusBadge
          :status="record.status"
        />
      </div>
      <dl class="detail-grid">
        <div v-if="record.notification_status"><dt>通知投递</dt><dd>{{ notificationLabels[record.notification_status] || record.notification_status }}</dd></div>
        <div>
          <dt>时间</dt>
          <dd>{{ formatTime(record.created_at) }}</dd>
        </div>
        <div>
          <dt>方向</dt>
          <dd>
            {{
              record.direction === 'inbound'
                ? '接收'
                : record.direction === 'outbound'
                  ? '发送'
                  : '—'
            }}
          </dd>
        </div>
        <div>
          <dt>发送方</dt>
          <dd>
            <button class="copy-value" @click="copyText(record.sender)">
              {{ record.sender || '—' }} <span>复制</span>
            </button>
          </dd>
        </div>
        <div>
          <dt>接收方</dt>
          <dd>
            <button class="copy-value" @click="copyText(record.receiver)">
              {{ record.receiver || '—' }} <span>复制</span>
            </button>
          </dd>
        </div>
        <div>
          <dt>SIM</dt>
          <dd>{{ formatSimSlot(record.sim_id) }}</dd>
        </div>
        <div>
          <dt>ICCID</dt>
          <dd>{{ record.iccid || '—' }}</dd>
        </div>
      </dl>
      <section class="detail-section">
        <div class="section-heading">
          <h3>短信正文</h3>
          <el-button text type="primary" @click="copyText(record.content)">复制正文</el-button>
        </div>
        <div class="message-body">{{ record.content || '—' }}</div>
      </section>
      <p v-if="record.error" class="error-text">{{ record.error }}</p>
    </template>
  </DetailDrawer>
</template>
<script setup>
import DetailDrawer from './DetailDrawer.vue'
import DeviceIdentity from './DeviceIdentity.vue'
import StatusBadge from './StatusBadge.vue'
import { formatTime, formatSimSlot } from '../utils/format'
import { copyText } from '../utils/clipboard.js'
defineProps({ modelValue: Boolean, record: Object, alias: String })
defineEmits(['update:modelValue'])
const notificationLabels = { delivered: '管理端通知已完成', pending: '管理端通知待完成', failed: '通知失败', fallback: '设备兜底通知已完成', not_requested: '未配置此短信的通知' }
</script>
