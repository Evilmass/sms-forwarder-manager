<template>
  <div class="page">
    <div class="page-header"><div><h2>SIM 档案</h2><p class="page-description">按卡片保留身份与保号记录，换设备后仍可追踪。</p></div><span class="count-pill"><strong>{{ total }}</strong>张卡片</span></div>
    <div class="content-card filter-card">
      <el-form label-position="top" class="filter-form">
        <el-form-item label="设备"><el-select v-model="filters.device_id" clearable filterable placeholder="全部设备" @change="applyFilters"><el-option v-for="d in devices" :key="d.device_id" :label="deviceDisplayLabel(d)" :value="d.device_id" /></el-select></el-form-item>
        <el-form-item class="filter-actions"><el-button @click="resetFilters">重置</el-button></el-form-item>
      </el-form>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="cards" class="desktop-table" empty-text="等待设备上报 SIM 身份">
        <el-table-column label="卡片 / 号码" min-width="180"><template #default="{ row }"><strong>{{ row.alias || '未命名 SIM' }}</strong><div>{{ row.phone_number || '号码未填写' }}</div><div class="muted text-small">{{ row.carrier_name || '运营商未知' }}</div></template></el-table-column>
        <el-table-column label="最近位置" min-width="180"><template #default="{ row }"><DeviceIdentity v-if="row.device_id" :device-id="row.device_id" :alias="getDeviceAlias(row.device_id)" /><div>{{ formatSimSlot(row.sim_id) }} · {{ row.present ? '最近确认有卡' : '已移出 / 未确认' }}</div></template></el-table-column>
        <el-table-column label="最近保号成功" min-width="160"><template #default="{ row }">{{ formatTime(row.last_success_at) }}</template></el-table-column>
        <el-table-column label="操作" width="170"><template #default="{ row }"><el-button link type="primary" @click="openEdit(row)">详情</el-button><el-button link :disabled="!canPrioritize(row)" @click="openPriority(row)">优先收信</el-button></template></el-table-column>
      </el-table>
      <div class="mobile-records">
        <div v-for="row in cards" :key="row.iccid" class="record-card"><div class="record-top"><strong>{{ row.alias || '未命名 SIM' }}</strong><span>{{ row.carrier_name || '—' }}</span></div><p>{{ row.phone_number || '号码未填写' }}</p><DeviceIdentity v-if="row.device_id" :device-id="row.device_id" :alias="getDeviceAlias(row.device_id)" /><div class="record-meta">{{ formatSimSlot(row.sim_id) }} · {{ row.present ? '最近确认有卡' : '已移出 / 未确认' }}</div><div class="record-meta">最近保号成功 {{ formatTime(row.last_success_at) }}</div><div class="row-actions"><el-button text type="primary" @click="openEdit(row)">详情</el-button><el-button text :disabled="!canPrioritize(row)" @click="openPriority(row)">优先收信</el-button></div></div>
        <el-empty v-if="!loading && !cards.length" description="等待设备上报 SIM 身份" :image-size="70" />
      </div>
      <ListPagination v-model:page="currentPage" v-model:size="pageSize" :total="total" @page-change="changePage" @size-change="changeSize" />
    </div>
    <p class="muted text-small">卡片位置来自最近上报。Air8000 同时只激活一张卡，另一张按轮询等待收信。</p>
    <el-dialog v-model="editVisible" title="SIM 档案详情" width="480px" :close-on-click-modal="false">
      <dl v-if="selected" class="detail-grid"><div><dt>ICCID</dt><dd>{{ selected.iccid }}</dd></div><div><dt>最近确认</dt><dd>{{ formatTime(selected.observed_at) }}</dd></div></dl>
      <el-form label-position="top"><el-form-item label="卡片名称"><el-input v-model="edit.alias" maxlength="60" /></el-form-item><el-form-item label="手机号码"><el-input v-model="edit.phone_number" maxlength="32" /></el-form-item></el-form>
      <template #footer><el-button @click="editVisible = false">取消</el-button><el-button type="primary" :loading="saving" @click="saveCard">保存</el-button></template>
    </el-dialog>
    <el-dialog v-model="priorityVisible" title="临时优先收信" width="480px" :close-on-click-modal="false">
      <template v-if="selected"><p>{{ selected.alias || selected.phone_number || selected.iccid }} · {{ formatSimSlot(selected.sim_id) }}</p><p class="muted">等待验证码时临时停留在这张卡。到期或设备重启后恢复轮询；其他卡在此期间离线。</p><p v-if="priority.active">当前 {{ formatSimSlot(priority.sim_id) }} 优先，最近上报剩余 {{ priority.remaining_seconds }} 秒。</p><p v-if="priority.cooldown" class="muted">另一张卡正在补充轮询，结束后可再次优先收信。</p><el-form label-position="top"><el-form-item label="持续时间"><el-segmented v-model="duration" :options="durations" /></el-form-item></el-form></template>
      <template #footer><el-button @click="priorityVisible = false">关闭</el-button><el-button v-if="priority.active" :loading="saving" @click="prioritize(0)">恢复轮询</el-button><el-button type="primary" :disabled="priority.active || Boolean(priority.cooldown)" :loading="saving" @click="prioritize(duration)">开始优先收信</el-button></template>
    </el-dialog>
  </div>
</template>
<script setup>
import { computed, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import ListPagination from '../components/ListPagination.vue'
import { getSimCards, updateSimCard, sendDeviceCommand, getCommand } from '../api'
import { usePagedList } from '../composables/usePagedList'
import { deviceDisplayLabel, formatTime, formatSimSlot } from '../utils/format'
import { deviceSnapshot } from '../utils/keepalive'
import { createCommandTracker } from '../utils/commandStatus'
const filters = reactive({ device_id: '' })
const editVisible = ref(false), priorityVisible = ref(false), saving = ref(false), selected = ref(null)
const edit = reactive({ alias: '', phone_number: '' }), duration = ref(180)
const durations = [{ label: '3 分钟', value: 180 }, { label: '5 分钟', value: 300 }, { label: '10 分钟', value: 600 }]
const { items: cards, devices, getDeviceAlias, loading, currentPage, pageSize, total, load, applyFilters, resetFilters, changePage, changeSize } = usePagedList({ fetcher: getSimCards, filters, loadDevices: true, paused: () => editVisible.value || priorityVisible.value || saving.value, errorMessage: '加载 SIM 档案失败' })
const deviceFor = (card) => devices.value.find((d) => d.device_id === card?.device_id)
const canPrioritize = (card) => Boolean(card.present && deviceFor(card)?.is_online && deviceSnapshot(deviceFor(card)).sim_priority_protocol === 1)
const priority = computed(() => { const value = deviceSnapshot(deviceFor(selected.value)).sim_priority || {}; return { ...value, cooldown: value.cooldown_sim_id != null } })
const tracker = createCommandTracker(getCommand, (result) => { ElMessage({ type: result.type, message: result.message }); load() })
onUnmounted(tracker.stop)
function openEdit(card) { selected.value = card; Object.assign(edit, { alias: card.alias || '', phone_number: card.phone_number || '' }); editVisible.value = true }
function openPriority(card) { selected.value = card; duration.value = 180; priorityVisible.value = true }
async function saveCard() {
  if (saving.value) return
  saving.value = true
  try { await updateSimCard(selected.value.iccid, { ...edit }); editVisible.value = false; ElMessage.success('SIM 档案已保存'); await load() }
  catch (err) { ElMessage.error(err.message) }
  finally { saving.value = false }
}
async function prioritize(seconds) {
  if (saving.value) return
  saving.value = true
  try { const result = await sendDeviceCommand(selected.value.device_id, 'prioritize_sim', { sim_id: selected.value.sim_id, expected_iccid: selected.value.iccid, duration_seconds: seconds }); tracker.track(result); priorityVisible.value = false }
  catch (err) { ElMessage.error(err.message) }
  finally { saving.value = false }
}
</script>
