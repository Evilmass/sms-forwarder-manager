<template>
  <el-dialog :model-value="true" title="定时重启" width="520px" :close-on-click-modal="false"
    :close-on-press-escape="!saving" :show-close="!saving" @close="emit('close')">
    <p class="muted">{{ device.alias || device.device_id }} · 北京时间（UTC+8）</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <div v-if="!schedule" v-loading="loading" style="min-height: 100px">
      <el-button v-if="error" @click="load">重新加载</el-button>
    </div>
    <template v-else>
      <el-alert :type="statusType" :title="statusTitle" :closable="false" />
      <p v-if="!schedule.supported" class="muted text-small">
        请更新设备脚本并等待状态上报。可以先保存计划，设备支持此功能后再同步生效。
      </p>
      <p v-if="schedule.sync_pending" class="muted text-small">
        {{ schedule.is_online ? '正在等待设备确认。' : '设备离线，将在上线后同步。' }}
        生效前设备仍按上次确认的计划执行，关闭计划也需设备确认。
      </p>
      <p v-if="schedule.last_error" class="error-text text-small">{{ schedule.last_error }}</p>
      <p v-if="schedule.reported?.clock_ready === false" class="error-text text-small">设备尚未校时，校时完成后才会执行。</p>
      <p v-if="schedule.reported?.persistence_valid === false" class="error-text text-small">设备计划存储异常，定时重启已暂停。</p>
      <el-form :model="form" label-position="top" :disabled="saving" class="reboot-form">
        <el-form-item label="启用定时重启">
          <el-switch v-model="form.enabled" aria-label="启用定时重启" />
        </el-form-item>
        <el-form-item label="重启时间" :error="timeError">
          <el-input v-model="form.time" type="time" aria-label="重启时间" />
        </el-form-item>
        <el-form-item label="执行日期" :error="form.weekdays.length ? '' : '请至少选择一天'">
          <div class="reboot-weekdays">
            <el-checkbox v-for="(day, index) in days" :key="day"
              :model-value="form.weekdays.includes(index + 1)" @change="toggleDay(index + 1, $event)">{{ day }}</el-checkbox>
          </div>
          <el-button link type="primary" @click="form.weekdays = [1, 2, 3, 4, 5, 6, 7]">每天</el-button>
        </el-form-item>
      </el-form>
      <p class="text-small">已保存计划的下次时间：{{ formatTime(schedule.next_run_at) }}<span v-if="schedule.sync_pending">（待生效）</span></p>
      <p v-if="schedule.reported?.last_trigger_ts" class="muted text-small">
        设备最近触发：{{ formatTime(new Date(schedule.reported.last_trigger_ts * 1000).toISOString()) }}
      </p>
      <p class="muted text-small">
        计划由设备保存，断网后仍执行。开机时跳过错过的时间；发短信或切换 SIM 时最多延后 5 分钟，超时跳过本次。
      </p>
    </template>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">关闭</el-button>
      <el-button v-if="schedule?.sync_pending && schedule?.supported" :disabled="saving" @click="resync">重试同步</el-button>
      <el-button type="primary" :loading="saving" :disabled="!schedule || !!timeError || !form.weekdays.length" @click="save">保存计划</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getRebootSchedule, saveRebootSchedule, syncRebootSchedule } from '../api'
import { useAutoRefresh } from '../composables/useAutoRefresh'
import { formatTime } from '../utils/format'

const props = defineProps({ device: { type: Object, required: true } })
const emit = defineEmits(['close'])
const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const form = reactive({ enabled: false, time: '03:00', weekdays: [], version: 0 })
const schedule = ref(null), loading = ref(true), saving = ref(false), error = ref('')
let disposed = false, generation = 0
const timeError = computed(() => /^([01]\d|2[0-3]):[0-5]\d$/.test(form.time || '') ? '' : '请选择有效时间')
const statusTitle = computed(() => ({
  disabled: '尚未启用定时重启', unsupported: '等待设备升级', pending: '已保存，等待设备确认',
  failed: '已保存，同步失败，可重试', synced: schedule.value?.enabled ? '设备已确认，计划已生效' : '设备已确认，定时重启已关闭',
  unknown: '确认超时，生效状态不确定，可重试同步',
})[schedule.value?.sync_state] || '等待设备确认')
const statusType = computed(() => schedule.value?.sync_state === 'synced' ? 'success'
  : ['failed', 'unsupported', 'pending', 'unknown'].includes(schedule.value?.sync_state) ? 'warning' : 'info')

function toggleDay(day, checked) {
  form.weekdays = checked ? [...form.weekdays, day].sort() : form.weekdays.filter(item => item !== day)
}

async function load() {
  if (saving.value) return
  const request = ++generation
  try {
    const data = await getRebootSchedule(props.device.device_id)
    if (disposed || request !== generation) return
    if (!schedule.value) Object.assign(form, { enabled: data.enabled, time: data.time, weekdays: [...data.weekdays], version: data.version })
    schedule.value = data
    error.value = ''
  } catch (err) {
    if (!disposed && request === generation) error.value = '加载失败：' + err.message
  } finally {
    if (!disposed && request === generation) loading.value = false
  }
}

async function submit(action, updateVersion = false) {
  if (saving.value) return
  saving.value = true
  ++generation
  try {
    const data = await action()
    if (disposed) return
    schedule.value = data
    if (updateVersion) form.version = data.version
    error.value = ''
    ElMessage({ type: data.sync_state === 'synced' ? 'success' : 'warning', message: statusTitle.value })
  } catch (err) {
    if (!disposed) error.value = err.message
  } finally {
    if (!disposed) saving.value = false
  }
}

function save() {
  if (!schedule.value || timeError.value || !form.weekdays.length) return
  const payload = { ...form, weekdays: [...form.weekdays] }
  return submit(() => saveRebootSchedule(props.device.device_id, payload), true)
}

function resync() {
  return submit(() => syncRebootSchedule(props.device.device_id))
}

const { startAutoRefresh, stopAutoRefresh } = useAutoRefresh(load, 5000)
onMounted(startAutoRefresh)
onUnmounted(() => { disposed = true; ++generation; stopAutoRefresh() })
</script>

<style scoped>
.reboot-form { margin-top: 20px; }
.reboot-weekdays { display: flex; flex-wrap: wrap; gap: 0 16px; width: 100%; }
.reboot-weekdays .el-checkbox { margin-right: 0; }
</style>
