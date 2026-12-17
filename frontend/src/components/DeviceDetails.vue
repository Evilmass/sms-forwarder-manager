<template>
  <DetailDrawer
    :model-value="modelValue"
    title="设备详情"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <template v-if="device">
      <div class="detail-heading">
        <DeviceIdentity :device="device" :model="device.device_model || device.project" />
        <el-tag :type="device.is_online ? 'success' : 'info'">{{
          device.is_online ? '在线' : '离线'
        }}</el-tag>
      </div>
      <section v-for="group in groups" :key="group.title" class="detail-section">
        <h3>{{ group.title }}</h3>
        <dl class="detail-grid">
          <div v-for="[label, value] in group.fields" :key="label">
            <dt>{{ label }}</dt>
            <dd>{{ value ?? '—' }}</dd>
          </div>
        </dl>
      </section>
      <section class="detail-section">
        <h3>基站信息</h3>
        <p v-if="!cells.length" class="muted">暂无基站信息</p>
        <dl v-for="(cell, index) in cells" :key="index" class="detail-grid cell-detail">
          <div v-for="(value, key) in cell" :key="key">
            <dt>{{ key }}</dt>
            <dd>{{ value ?? '—' }}</dd>
          </div>
        </dl>
      </section>
      <p class="muted text-small">
        最后上报：{{ formatTime(device.last_seen || device.last_seen_at) }}
      </p>
    </template>
  </DetailDrawer>
</template>
<script setup>
import { computed } from 'vue'
import DetailDrawer from './DetailDrawer.vue'
import DeviceIdentity from './DeviceIdentity.vue'
import { parseCellInfo } from '../utils/status.js'
import { formatTime, formatSimSlot } from '../utils/format'
import { deviceSnapshot } from '../utils/keepalive'
const props = defineProps({ modelValue: Boolean, device: Object })
defineEmits(['update:modelValue'])
const cells = computed(() => parseCellInfo(props.device))
const units = (value, unit) => (value == null ? '—' : `${value} ${unit}`)
const groups = computed(() => {
  const d = props.device || {}
  const raw = deviceSnapshot(d), sms = raw.diagnostics?.util_sms || {}, notify = raw.diagnostics?.util_notify || {}
  return [
    {
      title: '短信可靠性',
      fields: [
        ['等待管理端确认', sms.inbox_pending ?? '未上报'],
        ['收件存储', sms.inbox_valid == null ? '未上报' : sms.inbox_valid ? '可用' : '异常'],
        ['收件写入失败次数', sms.inbox_persist_failures ?? '未上报'],
        ['内存待补存 / 溢出', `${sms.receive_queued ?? '—'} / ${sms.receive_overflow ?? '—'}`],
        ['发送状态', sms.send_quarantined == null ? '未上报' : sms.send_quarantined ? '已隔离，核查后重启' : '可发送'],
        ['设备通知模式', raw.notification_mode === 'auto' ? '等待管理端，超时兜底' : raw.notification_mode === 'direct' ? '设备直接通知' : '未上报'],
        ['待完成兜底', notify.fallback_pending ?? '未上报'],
        ['优先收信', raw.sim_priority?.active ? `${formatSimSlot(raw.sim_priority.sim_id)}，最近上报剩余 ${raw.sim_priority.remaining_seconds} 秒` : '普通轮询'],
      ],
    },
    {
      title: 'SIM 与号码',
      fields: [
        ['当前激活 SIM', formatSimSlot(d.sim_id)],
        ['本机号码', d.msisdn || '—'],
        ['运营商', d.carrier_name || d.carrier_code || '—'],
        ['注册状态', d.mobile_status || '—'],
      ],
    },
    {
      title: '网络与信号',
      fields: [
        ['网络', d.network || '—'],
        ['IP', d.ip || '—'],
        ['公网 IP', d.public_ip || '—'],
        ['信号 CSQ', d.signal ?? d.csq ?? '—'],
        ['RSSI', units(d.rssi, 'dBm')],
        ['RSRP', units(d.rsrp, 'dBm')],
        ['RSRQ', units(d.rsrq, 'dB')],
        ['SNR', units(d.snr, 'dB')],
      ],
    },
    {
      title: '设备标识',
      fields: [
        ['版本', d.version || '—'],
        ['IMEI', d.imei || '—'],
        ['ICCID', d.iccid || '—'],
        ['IMSI', d.imsi || '—'],
      ],
    },
  ]
})
</script>
