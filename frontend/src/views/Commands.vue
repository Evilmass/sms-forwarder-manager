<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>命令中心</h2>
        <p class="page-description">执行远程操作，跟踪设备的真实回执。</p>
      </div>
      <span class="count-pill"><strong>{{ total }}</strong>条命令</span>
    </div>
    <div class="content-card">
      <div class="section-heading">
        <h3>设备操作</h3>
        <span class="muted text-small">下发后等待设备确认</span>
      </div>
      <div class="command-toolbar">
        <el-select
          v-model="quickDeviceId"
          filterable
          allow-create
          placeholder="选择设备"
          aria-label="操作设备"
        >
          <el-option
            v-for="d in deviceList"
            :key="d.device_id"
            :label="deviceDisplayLabel(d)"
            :value="d.device_id"
          />
        </el-select>
        <el-button type="primary" :icon="Message" @click="quickCmd('send-sms', { needArgs: true })"
          >发送短信</el-button
        >
        <el-dropdown trigger="click"
          ><el-button>更多操作</el-button
          ><template #dropdown
            ><el-dropdown-menu>
              <el-dropdown-item @click="quickCmd('switch-sim', { needArgs: true })"
                >切换 SIM</el-dropdown-item
              >
              <el-dropdown-item @click="quickCmd('device-info')">设备信息</el-dropdown-item>
              <el-dropdown-item @click="quickCmd('report-status')">状态上报</el-dropdown-item>
              <el-dropdown-item @click="quickCmd('set-poll-interval', { needArgs: true })"
                >短信轮询间隔</el-dropdown-item
              >
              <el-dropdown-item @click="quickCmd('test-notify', { needArgs: true })"
                >测试通知</el-dropdown-item
              >
              <el-dropdown-item divided :disabled="cmdLoading" @click="quickCmd('reboot')"
                ><span class="error-text">重启设备</span></el-dropdown-item
              >
            </el-dropdown-menu></template
          ></el-dropdown
        >
      </div>
      <div v-if="selectedDevice" class="record-meta">
        <span>当前激活 {{ formatSimSlot(selectedDevice.sim_id) }}</span
        ><span>{{ selectedDevice.msisdn || '号码待上报' }}</span
        ><span>{{ selectedDevice.carrier_name || '—' }}</span
        ><span>信号 {{ selectedDevice.signal ?? '—' }}</span
        ><span>{{ selectedDevice.mobile_status || '注册状态待上报' }}</span>
      </div>
    </div>
    <div class="content-card filter-card">
      <el-form :model="filterForm" label-position="top" class="filter-form">
        <el-form-item label="设备"
          ><el-select
            v-model="filterForm.device_id"
            filterable
            clearable
            allow-create
            placeholder="全部设备"
            @change="handleFilter"
            ><el-option
              v-for="d in deviceList"
              :key="d.device_id"
              :label="deviceDisplayLabel(d)"
              :value="d.device_id" /></el-select
        ></el-form-item>
        <el-form-item label="命令类型"
          ><el-select
            v-model="filterForm.command_type"
            clearable
            placeholder="全部类型"
            @change="handleFilter"
            ><el-option
              v-for="(label, value) in commandLabels"
              :key="value"
              :label="label"
              :value="value" /></el-select
        ></el-form-item>
        <el-form-item label="状态"
          ><el-select
            v-model="filterForm.status"
            clearable
            placeholder="全部状态"
            @change="handleFilter"
            ><el-option
              v-for="status in [
                'queued',
                'published',
                'processing',
                'succeeded',
                'failed',
                'publish_failed',
                'unknown',
              ]"
              :key="status"
              :label="statusPresentation(status).label"
              :value="status" /></el-select
        ></el-form-item>
        <el-form-item class="filter-actions"
          ><el-button type="primary" @click="handleFilter">查询</el-button
          ><el-button @click="resetFilters">重置</el-button
          ><el-button text @click="advanced = !advanced">{{
            advanced ? '收起时间' : '时间筛选'
          }}</el-button></el-form-item
        >
        <el-form-item v-if="advanced" label="时间范围" class="date-filter"
          ><el-date-picker
            v-model="filterForm.timeRange"
            type="datetimerange"
            range-separator="至"
            start-placeholder="开始"
            end-placeholder="结束"
            format="YYYY-MM-DD HH:mm:ss"
            value-format="YYYY-MM-DDTHH:mm:ss"
            @change="handleFilter"
        /></el-form-item>
      </el-form>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="commands" class="desktop-table" empty-text="暂无命令记录">
        <el-table-column label="命令 / 时间" min-width="132"
          ><template #default="{ row }"
            ><div class="record-title">{{ commandLabels[row.command] || row.command }}</div>
            <div class="muted text-small">{{ formatTime(row.created_at) }}</div></template
          ></el-table-column
        >
        <el-table-column label="设备" min-width="140"
          ><template #default="{ row }"
            ><DeviceIdentity
              :device-id="row.device_id"
              :alias="getDeviceAlias(row.device_id)" /></template
        ></el-table-column>
        <el-table-column label="状态" min-width="120"
          ><template #default="{ row }"
            ><StatusBadge :status="commandOutcome(row).status" /></template
        ></el-table-column>
        <el-table-column label="结果摘要" min-width="156"
          ><template #default="{ row }"
            ><button
              class="text-button message-preview"
              :class="{ 'error-text': row.error }"
              @click="detailCommand = row"
            >
              {{ row.error || commandOutcome(row).label }}
            </button></template
          ></el-table-column
        >
        <el-table-column width="65"
          ><template #default="{ row }"
            ><el-button text type="primary" size="small" @click="detailCommand = row"
              >详情</el-button
            ></template
          ></el-table-column
        >
      </el-table>
      <div class="mobile-records">
        <div v-for="row in commands" :key="row.command_id" class="record-card">
          <div class="record-top">
            <div class="record-title">{{ commandLabels[row.command] || row.command }}</div>
            <StatusBadge :status="commandOutcome(row).status" />
          </div>
          <DeviceIdentity :device-id="row.device_id" :alias="getDeviceAlias(row.device_id)" />
          <p v-if="row.error" class="error-text message-preview">{{ row.error }}</p>
          <div class="record-meta">
            <span>{{ formatTime(row.created_at) }}</span>
          </div>
          <div class="row-actions">
            <el-button text type="primary" size="small" @click="detailCommand = row"
              >查看回执</el-button
            >
          </div>
        </div>
        <el-empty v-if="!loading && !commands.length" description="暂无命令记录" :image-size="70" />
      </div>
      <ListPagination
        v-model:page="currentPage"
        v-model:size="pageSize"
        :total="total"
        @page-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </div>
    <DetailDrawer
      :model-value="Boolean(detailCommand)"
      title="命令详情"
      @update:model-value="!$event && (detailCommand = null)"
    >
      <template v-if="detailCommand">
        <div class="detail-heading">
          <DeviceIdentity
            :device-id="detailCommand.device_id"
            :alias="getDeviceAlias(detailCommand.device_id)"
          /><StatusBadge :status="commandOutcome(detailCommand).status" />
        </div>
        <dl class="detail-grid">
          <div>
            <dt>操作</dt>
            <dd>{{ commandLabels[detailCommand.command] || detailCommand.command }}</dd>
          </div>
          <div>
            <dt>时间</dt>
            <dd>{{ formatTime(detailCommand.created_at) }}</dd>
          </div>
          <div>
            <dt>命令 ID</dt>
            <dd>{{ detailCommand.command_id }}</dd>
          </div>
        </dl>
        <p v-if="detailCommand.error" class="error-text">{{ detailCommand.error }}</p>
        <section class="detail-section">
          <h3>命令载荷</h3>
          <pre class="json-block">{{ prettyJson(detailCommand.payload_json) }}</pre>
        </section>
        <section class="detail-section">
          <h3>设备回执</h3>
          <pre class="json-block">{{ prettyJson(detailCommand.result_json) }}</pre>
        </section>
      </template>
    </DetailDrawer>
    <!-- 命令弹窗 -->
    <el-dialog
      v-model="showCmdDialog"
      title="执行命令"
      width="520px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <el-form :model="cmdForm" label-position="top">
        <el-form-item label="设备 ID">
          <el-select
            v-model="cmdForm.deviceId"
            filterable
            allow-create
            placeholder="选择或输入设备 ID"
            style="width: 100%"
          >
            <el-option
              v-for="d in deviceList"
              :key="d.device_id"
              :label="deviceDisplayLabel(d)"
              :value="d.device_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="命令">
          <el-select v-model="cmdForm.command" style="width: 100%">
            <el-option label="发送短信" value="send-sms" />
            <el-option label="切换 SIM" value="switch-sim" />
            <el-option label="设备信息" value="device-info" />
            <el-option label="状态上报" value="report-status" />
            <el-option label="短信轮询间隔" value="set-poll-interval" />
            <el-option label="测试通知" value="test-notify" />
            <el-option label="重启设备" value="reboot" />
          </el-select>
        </el-form-item>
        <template v-if="cmdForm.command === 'send-sms'">
          <el-form-item label="接收方">
            <el-input v-model="cmdForm.receiver" placeholder="+8613800000000" />
          </el-form-item>
          <el-form-item label="内容">
            <el-input v-model="cmdForm.content" type="textarea" :rows="3" placeholder="短信内容" />
          </el-form-item>
        </template>
        <el-form-item v-if="cmdForm.command === 'switch-sim'" label="SIM">
          <el-select v-model="cmdForm.simId" style="width: 100%">
            <el-option label="SIM 0" value="0" />
            <el-option label="SIM 1" value="1" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="cmdForm.command === 'set-poll-interval'" label="间隔(ms)">
          <el-input-number
            v-model="cmdForm.pollInterval"
            :min="10000"
            :step="10000"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item v-if="cmdForm.command === 'test-notify'" label="渠道">
          <el-select
            v-model="cmdForm.notifyChannel"
            clearable
            placeholder="留空测试全部已启用渠道"
            style="width: 100%"
          >
            <el-option
              v-for="item in deviceNotifyChannels"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCmdDialog = false">取消</el-button>
        <el-button type="primary" @click="doExecute" :loading="cmdLoading">执行</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onUnmounted, computed, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getCommands,
  sendSmsCommand,
  switchSimCommand,
  deviceInfoCommand,
  reportStatusCommand,
  rebootDeviceCommand,
  setPollIntervalCommand,
  testNotifyCommand,
} from '../api'
import { usePagedList } from '../composables/usePagedList'
import { getCommand } from '../api'
import { createCommandTracker, commandOutcome } from '../utils/commandStatus.js'
const commandTracker = createCommandTracker(getCommand, (result) =>
  ElMessage({ type: result.type, message: result.message })
)
onUnmounted(commandTracker.stop)
import { deviceNotifyChannels } from '../constants/notificationChannels'
import { formatTime, formatSimSlot, deviceDisplayLabel } from '../utils/format'
import { ElTable, ElTableColumn, ElDatePicker } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/date-picker/style/css'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import StatusBadge from '../components/StatusBadge.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import ListPagination from '../components/ListPagination.vue'
import { Message } from '@element-plus/icons-vue'
import { commandLabels, prettyJson, statusPresentation } from '../utils/status.js'
const detailCommand = ref(null)
const advanced = ref(false)

const quickDeviceId = ref('')
const filterForm = reactive({
  device_id: null,
  timeRange: null,
  command_type: '',
  status: '',
})

const {
  items: commands,
  loading,
  currentPage,
  pageSize,
  total,
  devices: deviceList,
  getDeviceAlias,
  load,
  applyFilters: handleFilter,
  changePage: handlePageChange,
  changeSize: handleSizeChange,
  resetFilters,
} = usePagedList({
  fetcher: getCommands,
  filters: filterForm,
  loadDevices: true,
  paused: () => showCmdDialog.value || cmdLoading.value,
  onLoaded: () => {
    // 快捷操作默认指向最近设备；筛选条件仍保持“全部”语义
    if (!quickDeviceId.value && deviceList.value.length > 0) {
      quickDeviceId.value = deviceList.value[0].device_id
    }
  },
})

// 根据选中的设备 ID 查找当前设备信息（含 SIM 卡槽等）
const selectedDevice = computed(() => {
  if (!quickDeviceId.value) return null
  return deviceList.value.find((d) => d.device_id === quickDeviceId.value) || null
})

const showCmdDialog = ref(false)
const cmdLoading = ref(false)
const cmdForm = ref({
  deviceId: '',
  command: 'device-info',
  receiver: '',
  content: '',
  simId: '0',
  pollInterval: 3600000,
  notifyChannel: '',
})

const commandMap = {
  'send-sms': sendSmsCommand,
  'switch-sim': switchSimCommand,
  'device-info': deviceInfoCommand,
  'report-status': reportStatusCommand,
  'set-poll-interval': setPollIntervalCommand,
  'test-notify': testNotifyCommand,
  reboot: rebootDeviceCommand,
}

async function confirmReboot(deviceId) {
  const device = deviceList.value.find((item) => item.device_id === deviceId)
  try {
    await ElMessageBox.confirm(
      `确定要重启设备「${deviceDisplayLabel(device || { device_id: deviceId })}」吗？设备执行重启时会暂时离线，请等待重新上线。`,
      '重启设备',
      { confirmButtonText: '重启', cancelButtonText: '取消', type: 'warning', customStyle: { width: '420px' } }
    )
    return true
  } catch {
    return false
  }
}

async function quickCmd(command, opts = {}) {
  if (cmdLoading.value) return
  const deviceId = quickDeviceId.value.trim()
  if (!deviceId) {
    ElMessage.warning('请先选择设备 ID')
    return
  }
  if (opts.needArgs) {
    cmdForm.value.deviceId = deviceId
    cmdForm.value.command = command
    showCmdDialog.value = true
    return
  }
  cmdLoading.value = true
  try {
    if (command === 'reboot' && !(await confirmReboot(deviceId))) return
    const fn = commandMap[command]
    if (fn) {
      const res = await fn(deviceId)
      if (res?.published === false) {
        throw new Error(res.publish_error || 'MQTT 未连接')
      }
      commandTracker.track(res)
      load()
    }
  } catch (err) {
    ElMessage.error('发送失败: ' + err.message)
  } finally {
    cmdLoading.value = false
  }
}

async function doExecute() {
  if (cmdLoading.value) return
  if (!cmdForm.value.deviceId) {
    ElMessage.warning('请选择设备')
    return
  }
  cmdLoading.value = true
  try {
    const { command, deviceId, receiver, content, simId, pollInterval, notifyChannel } =
      cmdForm.value
    const fn = commandMap[command]
    if (!fn) {
      ElMessage.error('未知命令')
      return
    }
    if (command === 'reboot' && !(await confirmReboot(deviceId))) return
    let result
    if (command === 'send-sms') {
      result = await fn(deviceId, receiver, content)
    } else if (command === 'switch-sim') {
      result = await fn(deviceId, simId)
    } else if (command === 'set-poll-interval') {
      result = await fn(deviceId, pollInterval)
    } else if (command === 'test-notify') {
      result = await fn(deviceId, notifyChannel || undefined)
    } else {
      result = await fn(deviceId)
    }
    if (result?.published === false) {
      throw new Error(result.publish_error || 'MQTT 未连接')
    }
    commandTracker.track(result)
    showCmdDialog.value = false
    load()
  } catch (err) {
    ElMessage.error('发送失败: ' + err.message)
  } finally {
    cmdLoading.value = false
  }
}
</script>
<style scoped>
.command-toolbar {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.command-toolbar .el-select {
  width: 280px;
}
@media (max-width: 767px) {
  .command-toolbar .el-select {
    width: 100%;
  }
}
</style>
