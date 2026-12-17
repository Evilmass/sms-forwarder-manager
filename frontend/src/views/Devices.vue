<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>设备管理</h2>
        <p class="page-description">连接状态、SIM 与号码，集中管理。</p>
      </div>
      <span class="count-pill"><strong>{{ total }}</strong>台设备</span>
    </div>
    <div class="content-card filter-card">
      <el-form :model="filterForm" label-position="top" class="filter-form">
        <el-form-item label="在线状态"
          ><el-select
            v-model="filterForm.status"
            clearable
            placeholder="全部设备"
            @change="handleFilter"
            ><el-option label="在线" value="online" /><el-option
              label="离线"
              value="offline" /></el-select
        ></el-form-item>
        <el-form-item class="filter-actions"
          ><el-button type="primary" @click="handleFilter">查询</el-button
          ><el-button @click="resetFilters">重置</el-button></el-form-item
        >
      </el-form>
    </div>
    <div v-if="selectedDevices.length" class="batch-toolbar">
      <div class="inline-group">
        <span class="batch-count">已选 {{ selectedDevices.length }} 台</span
        ><el-button text size="small" @click="selectedDevices = []">取消选择</el-button>
      </div>
      <div class="row-actions">
        <el-button size="small" :loading="batchLoading" @click="runBatchCommand('report_status')"
          >刷新状态</el-button
        >
        <el-button
          size="small"
          type="primary"
          :disabled="batchLoading"
          @click="openBatchDialog('send-sms')"
          >发送短信</el-button
        >
        <el-dropdown trigger="click"
          ><el-button size="small" :disabled="batchLoading">更多操作</el-button
          ><template #dropdown
            ><el-dropdown-menu>
              <el-dropdown-item @click="runBatchCommand('device_info')">设备信息</el-dropdown-item>
              <el-dropdown-item @click="openBatchDialog('set-poll-interval')"
                >轮询间隔</el-dropdown-item
              >
              <el-dropdown-item @click="openBatchDialog('switch-sim')">切换 SIM</el-dropdown-item>
              <el-dropdown-item divided @click="confirmBatchReboot"
                ><span class="error-text">重启设备</span></el-dropdown-item
              >
            </el-dropdown-menu></template
          ></el-dropdown
        >
      </div>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="devices" row-key="device_id" class="desktop-table" empty-text="暂无设备数据">
        <el-table-column width="38"
          ><template #header
            ><el-checkbox
              :model-value="allPageSelected"
              :indeterminate="somePageSelected && !allPageSelected"
              aria-label="选择本页设备"
              @change="togglePage" /></template
          ><template #default="{ row }"
            ><el-checkbox
              :model-value="isSelected(row)"
              :aria-label="'选择 ' + (row.alias || row.device_id)"
              @change="(value) => toggleSelection(row, value)" /></template
        ></el-table-column>
        <el-table-column label="设备" min-width="150"
          ><template #default="{ row }">
            <div v-if="editingAliasId === row.device_id" class="inline-group">
              <el-input
                v-model="editingAliasValue"
                size="small"
                aria-label="设备别名"
                @keyup.enter="saveAlias(row)"
                @keyup.escape="cancelAliasEdit"
              /><el-button size="small" @click="saveAlias(row)">保存</el-button
              ><el-button size="small" text @click="cancelAliasEdit">取消</el-button>
            </div>
            <template v-else
              ><button class="text-button" @click="detailDevice = row">
                <DeviceIdentity :device="row" :model="row.device_model || row.project" /></button
              ><el-button
                link
                size="small"
                type="primary"
                :aria-label="'编辑 ' + row.device_id + ' 的别名'"
                @click="startAliasEdit(row)"
                >编辑别名</el-button
              ></template
            >
          </template></el-table-column
        >
        <el-table-column label="状态" min-width="66"
          ><template #default="{ row }"
            ><span class="online-status" :class="{ 'is-online': row.is_online }">{{
              row.is_online ? '在线' : '离线'
            }}</span></template
          ></el-table-column
        >
        <el-table-column label="当前 SIM / 号码" min-width="145"
          ><template #default="{ row }"
            ><div>{{ row.msisdn || '—' }}</div>
            <div class="muted text-small">
              {{ row.sim_id == null ? '槽位待上报' : formatSimSlot(row.sim_id) + ' · 当前激活' }}
            </div></template
          ></el-table-column
        >
        <el-table-column label="网络 / 运营商" min-width="112"
          ><template #default="{ row }"
            ><div>{{ row.network || '—' }}</div>
            <div class="muted text-small">
              {{ row.carrier_name || row.carrier_code || '—' }}
            </div></template
          ></el-table-column
        >
        <el-table-column label="信号" min-width="58"
          ><template #default="{ row }"
            ><span class="mono">{{ row.signal ?? '—' }}</span></template
          ></el-table-column
        >
        <el-table-column label="最后上报" min-width="112"
          ><template #default="{ row }"
            ><span class="muted text-small">{{
              formatTime(row.last_seen || row.last_seen_at)
            }}</span></template
          ></el-table-column
        >
        <el-table-column label="操作" width="60"
          ><template #default="{ row }"
            ><el-dropdown trigger="click"
              ><el-button text size="small">更多</el-button
              ><template #dropdown
                ><el-dropdown-menu
                  ><el-dropdown-item @click="detailDevice = row">查看详情</el-dropdown-item
                  ><el-dropdown-item @click="startAliasEdit(row)">编辑别名</el-dropdown-item
                  ><el-dropdown-item @click="rebootDevice = row">定时重启</el-dropdown-item
                  ><el-dropdown-item :disabled="Boolean(rebootingDeviceId)" @click="handleReboot(row)"
                    ><span class="error-text">重启设备</span></el-dropdown-item
                  ><el-dropdown-item divided @click="handleDelete(row)"
                    ><span class="error-text">删除设备</span></el-dropdown-item
                  ></el-dropdown-menu
                ></template
              ></el-dropdown
            ></template
          ></el-table-column
        >
      </el-table>
      <div class="mobile-records">
        <div
          class="record-card"
          :class="{ 'is-selected': isSelected(row) }"
          v-for="row in devices"
          :key="row.device_id"
        >
          <div class="record-top">
            <div class="inline-group">
              <el-checkbox
                :model-value="isSelected(row)"
                :aria-label="'选择 ' + (row.alias || row.device_id)"
                @change="(value) => toggleSelection(row, value)"
              /><button class="text-button" @click="detailDevice = row">
                <DeviceIdentity :device="row" :model="row.device_model || row.project" />
              </button>
            </div>
            <span class="online-status" :class="{ 'is-online': row.is_online }">{{
              row.is_online ? '在线' : '离线'
            }}</span>
          </div>
          <div>{{ row.msisdn || '号码待上报' }}</div>
          <div class="record-meta">
            <span>{{
              row.sim_id == null ? '槽位待上报' : formatSimSlot(row.sim_id) + ' · 当前激活'
            }}</span
            ><span
              >{{ row.network || '—' }} / {{ row.carrier_name || row.carrier_code || '—' }}</span
            ><span>信号 {{ row.signal ?? '—' }}</span>
          </div>
          <div class="record-meta">
            最后上报 {{ formatTime(row.last_seen || row.last_seen_at) }}
          </div>
          <div v-if="editingAliasId === row.device_id" class="row-actions">
            <el-input
              v-model="editingAliasValue"
              aria-label="设备别名"
              @keyup.enter="saveAlias(row)"
              @keyup.escape="cancelAliasEdit"
            /><el-button size="small" @click="saveAlias(row)">保存</el-button
            ><el-button size="small" @click="cancelAliasEdit">取消</el-button>
          </div>
          <div v-else class="row-actions">
            <el-button text size="small" type="primary" @click="detailDevice = row"
              >查看详情</el-button
            ><el-button text size="small" @click="startAliasEdit(row)">编辑别名</el-button
            ><el-button text size="small" @click="rebootDevice = row">定时重启</el-button
            ><el-button text size="small" type="danger" :disabled="Boolean(rebootingDeviceId)" @click="handleReboot(row)"
              >重启设备</el-button
            ><el-button text size="small" type="danger" @click="handleDelete(row)">删除</el-button>
          </div>
        </div>
        <el-empty v-if="!loading && !devices.length" description="暂无设备数据" :image-size="70" />
      </div>
      <ListPagination
        v-model:page="currentPage"
        v-model:size="pageSize"
        :total="total"
        @page-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </div>
    <DeviceDetails
      :model-value="Boolean(detailDevice)"
      :device="detailDevice"
      @update:model-value="!$event && (detailDevice = null)"
    />
    <RebootSchedule v-if="rebootDevice" :device="rebootDevice" @close="rebootDevice = null" />
    <el-dialog
      v-model="batchDialog.visible"
      :title="batchDialogTitle"
      width="480px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <el-form :model="batchDialog" label-position="top">
        <template v-if="batchDialog.command === 'send-sms'"
          ><el-form-item label="接收方"
            ><el-input
              v-model="batchDialog.receiver"
              placeholder="接收短信的手机号码" /></el-form-item
          ><el-form-item label="内容"
            ><el-input
              v-model="batchDialog.content"
              type="textarea"
              :rows="4"
              placeholder="短信内容" /></el-form-item
          ><el-alert
            type="info"
            :closable="false"
            :title="'将通过选中的 ' + selectedDevices.length + ' 台设备各发送一条短信。'"
        /></template>
        <el-form-item v-if="batchDialog.command === 'switch-sim'" label="SIM"
          ><el-select v-model="batchDialog.simId"
            ><el-option label="SIM 0" value="0" /><el-option label="SIM 1" value="1" /></el-select
        ></el-form-item>
        <el-form-item v-if="batchDialog.command === 'set-poll-interval'" label="轮询间隔（毫秒）"
          ><el-input-number v-model="batchDialog.pollInterval" :min="10000" :step="10000"
        /></el-form-item>
      </el-form>
      <template #footer
        ><el-button @click="batchDialog.visible = false">取消</el-button
        ><el-button type="primary" :loading="batchLoading" @click="submitBatchDialog"
          >执行</el-button
        ></template
      >
    </el-dialog>
  </div>
</template>

<script setup>
import { onUnmounted, computed, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import DeviceDetails from '../components/DeviceDetails.vue'
import RebootSchedule from '../components/RebootSchedule.vue'
import ListPagination from '../components/ListPagination.vue'
const detailDevice = ref(null)
const rebootDevice = ref(null)
const rebootingDeviceId = ref('')
import { getDevices, deleteDevice, updateDevice, sendBatchCommand, rebootDeviceCommand } from '../api'
import { formatTime, formatSimSlot, deviceDisplayLabel } from '../utils/format'
import { usePagedList } from '../composables/usePagedList'
import { useDevices } from '../composables/useDevices'
const { refreshDevices } = useDevices()
import { getCommand } from '../api'
import { createCommandTracker } from '../utils/commandStatus.js'
const commandTracker = createCommandTracker(getCommand, (result) =>
  ElMessage({ type: result.type, message: result.message })
)
onUnmounted(commandTracker.stop)

// 别名行内编辑
const editingAliasId = ref(null)
const editingAliasValue = ref('')

function startAliasEdit(row) {
  editingAliasId.value = row.device_id
  editingAliasValue.value = row.alias || ''
}

function cancelAliasEdit() {
  editingAliasId.value = null
  editingAliasValue.value = ''
}

async function saveAlias(row) {
  if (editingAliasId.value !== row.device_id) return
  const newAlias = editingAliasValue.value.trim()
  editingAliasId.value = null
  if (newAlias === (row.alias || '')) return
  try {
    await updateDevice(row.device_id, { alias: newAlias || null })
    row.alias = newAlias || null
    await Promise.all([load(), refreshDevices(true)])
    ElMessage.success('别名已更新')
  } catch (err) {
    ElMessage.error('更新别名失败: ' + err.message)
  }
}

const filterForm = reactive({
  status: '',
})

const {
  items: devices,
  loading,
  currentPage,
  pageSize,
  total,
  load,
  applyFilters: handleFilter,
  changePage: handlePageChange,
  changeSize: handleSizeChange,
  resetFilters,
} = usePagedList({
  fetcher: getDevices,
  filters: filterForm,
  paused: () => Boolean(editingAliasId.value) || batchDialog.visible || batchLoading.value,
})

// ==================== 批量操作 ====================
const selectedDevices = ref([])
const batchLoading = ref(false)
const batchDialog = reactive({
  visible: false,
  command: 'send-sms',
  receiver: '',
  content: '',
  simId: '0',
  pollInterval: 3600000,
})

const batchCommandLabels = {
  'send-sms': '批量发送短信',
  'switch-sim': '批量切换 SIM',
  'set-poll-interval': '批量设置短信轮询间隔',
}
const batchDialogTitle = computed(() => batchCommandLabels[batchDialog.command] || '批量操作')

function isSelected(row) {
  return selectedDevices.value.some((device) => device.device_id === row.device_id)
}
const allPageSelected = computed(() => devices.value.length > 0 && devices.value.every(isSelected))
const somePageSelected = computed(() => devices.value.some(isSelected))
function toggleSelection(row, selected) {
  selectedDevices.value = selectedDevices.value.filter(
    (device) => device.device_id !== row.device_id
  )
  if (selected) selectedDevices.value.push(row)
}
function togglePage(selected) {
  devices.value.forEach((row) => toggleSelection(row, selected))
}

function reportBatchResult(res) {
  for (const item of res?.results || []) commandTracker.track(item)
  const failed = (res?.results || []).filter((item) => !item.ok)
  if (!failed.length) {
    return
  }
  const detail = failed
    .slice(0, 3)
    .map((item) => `${item.device_id}（${item.error || '失败'}）`)
    .join('、')
  const suffix = failed.length > 3 ? ` 等 ${failed.length} 台` : ''
  ElMessage.warning(`${res.succeeded}/${res.total} 台已下发，下发失败: ${detail}${suffix}`)
}

async function runBatchCommand(command, args = {}) {
  const deviceIds = selectedDevices.value.map((d) => d.device_id)
  if (!deviceIds.length) {
    ElMessage.warning('请先勾选设备')
    return null
  }
  batchLoading.value = true
  try {
    const res = await sendBatchCommand(deviceIds, command, args)
    reportBatchResult(res)
    return res
  } catch (err) {
    ElMessage.error('批量命令失败: ' + err.message)
    return null
  } finally {
    batchLoading.value = false
  }
}

async function confirmBatchReboot() {
  const count = selectedDevices.value.length
  if (!count) {
    ElMessage.warning('请先勾选设备')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确定要重启选中的 ${count} 台设备吗？设备会立即断开连接，重启完成后自动重新上线（约需 30 秒至 1 分钟）。`,
      '危险操作确认',
      { confirmButtonText: '重启', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return // 用户取消
  }
  await runBatchCommand('reboot')
}

async function handleReboot(row) {
  if (rebootingDeviceId.value) return
  const deviceId = row.device_id
  rebootingDeviceId.value = deviceId
  try {
    try {
      await ElMessageBox.confirm(
        `确定要重启设备「${deviceDisplayLabel(row)}」吗？设备执行重启时会暂时离线，请等待重新上线。`,
        '重启设备',
        { confirmButtonText: '重启', cancelButtonText: '取消', type: 'warning', customStyle: { width: '420px' } }
      )
    } catch {
      return
    }
    const result = await rebootDeviceCommand(deviceId)
    if (result?.published === false) {
      throw new Error(result.publish_error || 'MQTT 未连接')
    }
    commandTracker.track(result)
  } catch (err) {
    ElMessage.error('发送失败: ' + err.message)
  } finally {
    rebootingDeviceId.value = ''
  }
}

function openBatchDialog(command) {
  if (!selectedDevices.value.length) {
    ElMessage.warning('请先勾选设备')
    return
  }
  batchDialog.command = command
  batchDialog.visible = true
}

const batchCommandMap = {
  'send-sms': 'send_sms',
  'switch-sim': 'switch_sim',
  'set-poll-interval': 'set_poll_interval',
}

async function submitBatchDialog() {
  const command = batchCommandMap[batchDialog.command]
  let args = {}
  if (batchDialog.command === 'send-sms') {
    if (!batchDialog.receiver.trim() || !batchDialog.content.trim()) {
      ElMessage.warning('请填写接收方和短信内容')
      return
    }
    args = {
      receiver: batchDialog.receiver.trim(),
      content: batchDialog.content,
    }
  } else if (batchDialog.command === 'switch-sim') {
    args = { sim_id: Number(batchDialog.simId) }
  } else if (batchDialog.command === 'set-poll-interval') {
    args = { interval_ms: batchDialog.pollInterval }
  }
  const result = await runBatchCommand(command, args)
  if (result) batchDialog.visible = false
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定要删除设备 "${row.alias ? row.alias + ' (' + row.device_id + ')' : row.device_id}" 及其关联短信、命令、定时任务和专属通知渠道吗？此操作不可恢复。`,
      '确认删除',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return // 用户取消
  }
  try {
    await deleteDevice(row.device_id)
    toggleSelection(row, false)
    ElMessage.success(
      `设备 "${row.alias ? row.alias + ' (' + row.device_id + ')' : row.device_id}" 已删除`
    )
    // 如果当前页删空则回到上一页
    if (devices.value.length === 1 && currentPage.value > 1) {
      currentPage.value--
    }
    load()
  } catch (err) {
    ElMessage.error('删除失败: ' + err.message)
  }
}
</script>
