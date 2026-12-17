<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>定时短信</h2>
        <p class="page-description">按目标 SIM 保号，跟踪成功时间、补偿进度和待处理异常。</p>
      </div>
      <div class="header-actions">
        <span class="count-pill"><strong>{{ total }}</strong>个任务</span>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建任务</el-button>
      </div>
    </div>
    <div class="content-card filter-card">
      <el-form :model="filterForm" label-position="top" class="filter-form">
        <el-form-item label="设备"
          ><el-select
            v-model="filterForm.device_id"
            filterable
            clearable
            placeholder="全部设备"
            @change="handleFilter"
            ><el-option
              v-for="d in deviceList"
              :key="d.device_id"
              :label="deviceDisplayLabel(d)"
              :value="d.device_id" /></el-select
        ></el-form-item>
        <el-form-item label="执行端"
          ><el-select
            v-model="filterForm.execution_mode"
            clearable
            placeholder="全部"
            @change="handleFilter"
            ><el-option label="管理端" value="backend" /><el-option
              label="设备端"
              value="device" /></el-select
        ></el-form-item>
        <el-form-item label="状态"
          ><el-select
            v-model="filterForm.enabled"
            clearable
            placeholder="全部状态"
            @change="handleFilter"
            ><el-option label="启用" :value="true" /><el-option
              label="停用"
              :value="false" /></el-select
        ></el-form-item>
        <el-form-item class="filter-actions"
          ><el-button type="primary" @click="handleFilter">查询</el-button
          ><el-button @click="resetFilters">重置</el-button></el-form-item
        >
      </el-form>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="tasks" class="desktop-table" empty-text="暂无定时短信任务">
        <el-table-column label="任务" min-width="128"
          ><template #default="{ row }"
            ><button class="text-button record-title" @click="detailTask = row">
              {{ row.name }}
            </button>
            <div class="row-actions">
              <el-switch
                v-model="row.enabled"
                :aria-label="row.name + '启用状态'"
                :loading="toggleLoadingId === row.id"
                size="small"
                @change="toggleTask(row)"
              /><span class="muted text-small">{{ row.enabled ? '启用' : '停用' }}</span>
            </div></template
          ></el-table-column
        >
        <el-table-column label="设备 / SIM" min-width="112"
          ><template #default="{ row }"
            ><DeviceIdentity
              :device-id="row.device_id"
              :alias="getDeviceAlias(row.device_id)"
            /><span class="muted text-small">{{ formatSimSlot(row.sim_id) }}</span></template
          ></el-table-column
        >
        <el-table-column label="下次发送 / 周期" min-width="116"
          ><template #default="{ row }"
            ><span class="text-small">{{ formatTime(row.next_run_at) }}</span>
            <div class="muted text-small">每 {{ row.interval_days }} 天</div></template
          ></el-table-column
        >
        <el-table-column label="执行端 / 同步" min-width="94"
          ><template #default="{ row }"
            ><div>{{ row.execution_mode === 'device' ? '设备端' : '管理端' }}</div>
            <el-tag
              v-if="row.execution_mode === 'device'"
              size="small"
              :type="isSyncPending(row) ? 'warning' : 'success'"
              >{{ isSyncPending(row) ? '待同步' : '已同步' }}</el-tag
            ></template
          ></el-table-column
        >
        <el-table-column label="最近结果" min-width="114"
          ><template #default="{ row }"
            ><StatusBadge :status="row.last_status" /><div v-if="pauseLabel(row)" class="text-small error-text">{{ pauseLabel(row) }}</div><button
              v-if="row.last_error"
              class="text-button error-text message-preview text-small"
              @click="detailTask = row"
            >
              {{ row.last_error }}
            </button></template
          ></el-table-column
        >
        <el-table-column label="操作" width="110"
          ><template #default="{ row }"
            ><div class="row-actions">
              <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button
              ><el-dropdown trigger="click"
                ><el-button link size="small">更多</el-button
                ><template #dropdown
                  ><el-dropdown-menu
                    ><el-dropdown-item @click="detailTask = row">查看详情</el-dropdown-item
                    ><el-dropdown-item :disabled="Boolean(row.paused_reason || row.handoff_device_id)" @click="runNow(row)">立即发送</el-dropdown-item
                    ><el-dropdown-item v-if="canResolveTask(row)" @click="openResolution(row)">核查执行结果</el-dropdown-item
                    ><el-dropdown-item
                      :disabled="row.execution_mode !== 'device'"
                      @click="syncDevice(row)"
                      >同步</el-dropdown-item
                    ><el-dropdown-item divided @click="removeTask(row)"
                      ><span class="error-text">删除任务</span></el-dropdown-item
                    ></el-dropdown-menu
                  ></template
                ></el-dropdown
              >
            </div></template
          ></el-table-column
        >
      </el-table>
      <div class="mobile-records">
        <div v-for="row in tasks" :key="row.id" class="record-card">
          <div class="record-top">
            <button class="text-button record-title" @click="detailTask = row">
              {{ row.name }}</button
            ><el-switch
              v-model="row.enabled"
              :aria-label="row.name + '启用状态'"
              :loading="toggleLoadingId === row.id"
              @change="toggleTask(row)"
            />
          </div>
          <DeviceIdentity :device-id="row.device_id" :alias="getDeviceAlias(row.device_id)" />
          <div class="record-meta">
            <span>{{ formatSimSlot(row.sim_id) }}</span
            ><span>{{ row.execution_mode === 'device' ? '设备端执行' : '管理端执行' }}</span
            ><span v-if="row.execution_mode === 'device'">{{
              isSyncPending(row) ? '待同步' : '已同步'
            }}</span
            ><span>每 {{ row.interval_days }} 天</span>
          </div>
          <div class="record-meta">下次发送 {{ formatTime(row.next_run_at) }}</div>
          <div class="record-meta"><StatusBadge :status="row.last_status" /><span class="error-text">{{ pauseLabel(row) }}</span></div>
          <div class="row-actions">
            <el-button text type="primary" size="small" @click="openEdit(row)">编辑</el-button
            ><el-dropdown trigger="click"
              ><el-button text size="small">更多操作</el-button
              ><template #dropdown
                ><el-dropdown-menu
                  ><el-dropdown-item @click="detailTask = row">查看详情</el-dropdown-item
                  ><el-dropdown-item :disabled="Boolean(row.paused_reason || row.handoff_device_id)" @click="runNow(row)">立即发送</el-dropdown-item
                  ><el-dropdown-item v-if="canResolveTask(row)" @click="openResolution(row)">核查执行结果</el-dropdown-item
                  ><el-dropdown-item
                    :disabled="row.execution_mode !== 'device'"
                    @click="syncDevice(row)"
                    >同步</el-dropdown-item
                  ><el-dropdown-item divided @click="removeTask(row)"
                    >删除任务</el-dropdown-item
                  ></el-dropdown-menu
                ></template
              ></el-dropdown
            >
          </div>
        </div>
        <el-empty
          v-if="!loading && !tasks.length"
          description="暂无定时短信任务"
          :image-size="70"
        />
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
      :model-value="Boolean(detailTask)"
      title="定时任务详情"
      @update:model-value="!$event && (detailTask = null)"
    >
      <template v-if="detailTask">
        <div class="detail-heading">
          <h3>{{ detailTask.name }}</h3>
          <StatusBadge :status="detailTask.last_status" />
        </div>
        <DeviceIdentity
          :device-id="detailTask.device_id"
          :alias="getDeviceAlias(detailTask.device_id)"
        />
        <dl class="detail-grid">
          <div><dt>目标 ICCID</dt><dd>{{ detailTask.expected_iccid || '待绑定' }}</dd></div>
          <div><dt>最近成功</dt><dd>{{ formatTime(detailTask.last_success_at) }}</dd></div>
          <div><dt>本轮截止</dt><dd>{{ formatTime(detailTask.deadline_at) }}</dd></div>
          <div><dt>补偿进度</dt><dd>{{ detailTask.retry_count || 0 }} / {{ detailTask.max_retries ?? 3 }} 次，每 {{ detailTask.retry_interval_minutes || 60 }} 分钟</dd></div>
          <div v-if="pauseLabel(detailTask)"><dt>当前处理状态</dt><dd>{{ pauseLabel(detailTask) }}</dd></div>
          <div v-if="detailTask.resolution_note"><dt>最近人工核查</dt><dd>{{ detailTask.resolution_note }}</dd></div>
          <div>
            <dt>接收方</dt>
            <dd>{{ detailTask.receiver }}</dd>
          </div>
          <div>
            <dt>SIM</dt>
            <dd>{{ formatSimSlot(detailTask.sim_id) }}</dd>
          </div>
          <div>
            <dt>下次发送</dt>
            <dd>{{ formatTime(detailTask.next_run_at) }}</dd>
          </div>
          <div>
            <dt>最近执行</dt>
            <dd>{{ formatTime(detailTask.last_run_at) }}</dd>
          </div>
          <div>
            <dt>执行端</dt>
            <dd>{{ detailTask.execution_mode === 'device' ? '设备端' : '管理端' }}</dd>
          </div>
          <div>
            <dt>周期</dt>
            <dd>{{ detailTask.interval_days }} 天</dd>
          </div>
        </dl>
        <section class="detail-section">
          <h3>短信正文</h3>
          <div class="message-body">{{ detailTask.content }}</div>
        </section>
        <p v-if="detailTask.last_error" class="error-text">{{ detailTask.last_error }}</p>
        <el-button v-if="canResolveTask(detailTask)" type="primary" @click="openResolution(detailTask)">核查执行结果</el-button>
      </template>
    </DetailDrawer>
    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑任务' : '新建任务'"
      width="560px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <el-form ref="taskFormRef" :model="taskForm" :rules="taskRules" label-position="top">
        <el-form-item label="任务名" prop="name">
          <el-input v-model="taskForm.name" maxlength="60" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="taskForm.enabled" />
        </el-form-item>
        <el-form-item label="设备" prop="device_id">
          <el-select
            v-model="taskForm.device_id"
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
        <el-form-item label="SIM" prop="sim_id">
          <el-segmented v-model="taskForm.sim_id" :options="currentSimOptions" />
        </el-form-item>
        <el-form-item label="目标卡片（ICCID）">
          <el-select v-model="taskForm.expected_iccid" clearable filterable allow-create placeholder="选择已识别的 SIM，或输入 ICCID" style="width: 100%">
            <el-option v-for="card in targetCards" :key="card.iccid" :value="card.iccid" :label="`${card.alias || card.phone_number || 'SIM'} · ${card.iccid}`" />
          </el-select>
          <p class="muted text-small">发信前核对卡片身份。尚未识别的卡片会暂停任务；更换设备或卡槽后需重新确认。</p>
          <el-checkbox v-if="editingId" v-model="reverifyCard">保存时重新核对目标卡并恢复任务</el-checkbox>
        </el-form-item>
        <el-form-item label="执行端" prop="execution_mode">
          <el-segmented v-model="taskForm.execution_mode" :options="modeOptions" />
        </el-form-item>
        <el-form-item label="接收方" prop="receiver">
          <el-input v-model="taskForm.receiver" placeholder="+8613800000000" />
        </el-form-item>
        <el-form-item label="内容" prop="content">
          <el-input
            v-model="taskForm.content"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="周期" prop="interval_days">
          <el-input-number
            v-model="taskForm.interval_days"
            :min="1"
            :step="30"
            style="width: 160px"
          />
          <span class="suffix-text">天</span>
        </el-form-item>
        <el-form-item label="下次发送" prop="next_run_at">
          <el-date-picker
            v-model="taskForm.next_run_at"
            type="datetime"
            format="YYYY-MM-DD HH:mm:ss"
            value-format="YYYY-MM-DDTHH:mm:ss"
            style="width: 100%"
          />
        </el-form-item>
        <div class="detail-grid">
          <el-form-item label="截止宽限（天）"><el-input-number v-model="taskForm.grace_days" :min="1" :max="30" /></el-form-item>
          <el-form-item label="最多补偿次数"><el-input-number v-model="taskForm.max_retries" :min="0" :max="10" /></el-form-item>
          <el-form-item label="补偿间隔（分钟）"><el-input-number v-model="taskForm.retry_interval_minutes" :min="1" :max="1440" /></el-form-item>
        </div>
        <p class="muted text-small">只有确认未提交发送时才自动补偿。结果不确定会暂停，等待核查；成功后开始下一周期。</p>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveTask">保存</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="resolutionVisible" title="核查执行结果" width="500px" :close-on-click-modal="false">
      <p>{{ resolutionTask?.name }} · {{ pauseLabel(resolutionTask) }}</p>
      <p class="muted">请结合设备记录或运营商记录核对。确认已发送会开始下一周期；确认未发送会重新安排本轮发送。设备超时后还需重启才能解除发送隔离。</p>
      <el-form label-position="top"><el-form-item label="核查结论"><el-select v-model="resolution.outcome" placeholder="选择已核实的结果"><el-option label="已确认发送" value="sent" /><el-option label="已确认未发送，重新安排" value="not_sent" /></el-select></el-form-item><el-form-item label="核查依据"><el-input v-model="resolution.note" type="textarea" :rows="3" maxlength="500" placeholder="记录核查依据" /></el-form-item></el-form>
      <template #footer><el-button @click="resolutionVisible = false">取消</el-button><el-button type="primary" :disabled="!resolution.outcome || !resolution.note.trim()" :loading="saving" @click="saveResolution">确认处理</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onUnmounted, computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ElTable, ElTableColumn, ElDatePicker } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/date-picker/style/css'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import StatusBadge from '../components/StatusBadge.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import ListPagination from '../components/ListPagination.vue'
import { Plus } from '@element-plus/icons-vue'
const detailTask = ref(null)
import {
  getScheduledSms,
  createScheduledSms,
  updateScheduledSms,
  deleteScheduledSms,
  runScheduledSmsNow,
  syncScheduledSmsToDevice,
  getSimCards,
  resolveScheduledSms,
} from '../api'
import { usePagedList } from '../composables/usePagedList'
import { getCommand } from '../api'
import { createCommandTracker } from '../utils/commandStatus.js'
const commandTracker = createCommandTracker(getCommand, (result) =>
  ElMessage({ type: result.type, message: result.message })
)
onUnmounted(commandTracker.stop)
import { formatTime, formatSimSlot, deviceDisplayLabel } from '../utils/format'
import { pauseLabel, canResolveTask, taskPatch } from '../utils/keepalive'

const saving = ref(false)
const dialogVisible = ref(false)
const taskFormRef = ref(null)
const editingId = ref(null)
const toggleLoadingId = ref(null)
const originalForm = ref({})
const reverifyCard = ref(false)
const cards = ref([])
const targetCards = computed(() => cards.value.filter((card) => card.present && card.sim_id === taskForm.sim_id))
const resolutionVisible = ref(false), resolutionTask = ref(null)
const resolution = reactive({ outcome: '', note: '' })

const filterForm = reactive({
  device_id: '',
  execution_mode: '',
  enabled: null,
})

const {
  items: tasks,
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
  fetcher: getScheduledSms,
  filters: filterForm,
  loadDevices: true,
  autoRefresh: true,
  paused: () => dialogVisible.value || resolutionVisible.value || saving.value || toggleLoadingId.value !== null,
  errorMessage: '加载定时短信失败',
})

const taskForm = reactive({
  name: '',
  enabled: true,
  device_id: '',
  sim_id: 0,
  execution_mode: 'backend',
  receiver: '',
  content: '',
  interval_days: 180,
  next_run_at: '',
  expected_iccid: '',
  grace_days: 3,
  max_retries: 3,
  retry_interval_minutes: 60,
})

const simOptions = [
  { label: 'SIM 0', value: 0 },
  { label: 'SIM 1', value: 1 },
]

const currentSimOptions = computed(() => {
  const device = deviceList.value.find((d) => d.device_id === taskForm.device_id)
  if (String(device?.device_model || '').toLowerCase() === 'air724ug') {
    return [{ label: 'SIM 0', value: 0 }]
  }
  return simOptions
})

const modeOptions = [
  { label: '管理端', value: 'backend' },
  { label: '设备端', value: 'device' },
]

const taskRules = {
  name: [{ required: true, message: '请输入任务名', trigger: 'blur' }],
  device_id: [{ required: true, message: '请选择设备', trigger: 'change' }],
  receiver: [{ required: true, message: '请输入接收方', trigger: 'blur' }],
  content: [{ required: true, message: '请输入短信内容', trigger: 'blur' }],
  interval_days: [{ required: true, message: '请输入周期', trigger: 'change' }],
  next_run_at: [{ required: true, message: '请选择下次发送时间', trigger: 'change' }],
}

function defaultNextRun(days = 180) {
  const d = new Date()
  d.setDate(d.getDate() + days)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

function resetTaskForm() {
  reverifyCard.value = false
  editingId.value = null
  taskForm.name = ''
  taskForm.enabled = true
  taskForm.device_id = deviceList.value[0]?.device_id || ''
  taskForm.sim_id = 0
  taskForm.execution_mode = 'backend'
  taskForm.receiver = ''
  taskForm.content = ''
  taskForm.interval_days = 180
  taskForm.next_run_at = defaultNextRun(180)
  Object.assign(taskForm, { expected_iccid: '', grace_days: 3, max_retries: 3, retry_interval_minutes: 60 })
}

function openCreate() {
  resetTaskForm()
  dialogVisible.value = true
  loadCards()
}

function openEdit(row) {
  reverifyCard.value = false
  editingId.value = row.id
  taskForm.name = row.name
  taskForm.enabled = row.enabled
  taskForm.device_id = row.device_id
  taskForm.sim_id = Number(row.sim_id || 0)
  taskForm.execution_mode = row.execution_mode || 'backend'
  taskForm.receiver = row.receiver
  taskForm.content = row.content
  taskForm.interval_days = Number(row.interval_days || 180)
  taskForm.next_run_at = row.next_run_at
    ? String(row.next_run_at).replace(/([+-]\d{2}:\d{2}|Z)$/i, '')
    : defaultNextRun(taskForm.interval_days)
  Object.assign(taskForm, { expected_iccid: row.expected_iccid || '', grace_days: row.grace_days ?? 3, max_retries: row.max_retries ?? 3, retry_interval_minutes: row.retry_interval_minutes ?? 60 })
  originalForm.value = formPayload()
  dialogVisible.value = true
  loadCards()
}

function formPayload() {
  return {
    name: taskForm.name,
    enabled: taskForm.enabled,
    device_id: taskForm.device_id,
    sim_id: Number(taskForm.sim_id),
    execution_mode: taskForm.execution_mode,
    receiver: taskForm.receiver,
    content: taskForm.content,
    interval_days: Number(taskForm.interval_days),
    next_run_at: taskForm.next_run_at,
    expected_iccid: taskForm.expected_iccid || null,
    grace_days: taskForm.grace_days,
    max_retries: taskForm.max_retries,
    retry_interval_minutes: taskForm.retry_interval_minutes,
  }
}

async function saveTask() {
  if (saving.value) return
  const valid = await taskFormRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    if (editingId.value) {
      const patch = taskPatch(originalForm.value, formPayload())
      if (reverifyCard.value) patch.expected_iccid = taskForm.expected_iccid || null
      if (!Object.keys(patch).length) { dialogVisible.value = false; return }
      if (['device_id', 'sim_id', 'expected_iccid', 'execution_mode'].some((key) => key in patch)) {
        try { await ElMessageBox.confirm('确认将任务绑定到所选设备、卡槽和 ICCID？原设备执行的任务会先等待停用确认，再交给新执行方。', '确认任务迁移', { confirmButtonText: '确认绑定', cancelButtonText: '取消', type: 'warning' }) }
        catch { return }
      }
      await updateScheduledSms(editingId.value, patch)
      ElMessage.success('任务已更新')
    } else {
      await createScheduledSms(formPayload())
      ElMessage.success('任务已创建')
    }
    dialogVisible.value = false
    load()
  } catch (err) {
    ElMessage.error('保存失败: ' + err.message)
  } finally {
    saving.value = false
  }
}

let cardRequest = 0
async function loadCards() {
  const request = ++cardRequest
  if (!taskForm.device_id) { cards.value = []; return }
  try { const result = await getSimCards({ device_id: taskForm.device_id, page_size: 200 }); if (request === cardRequest) cards.value = result.items || [] }
  catch (err) { if (request === cardRequest) { cards.value = []; ElMessage.error('加载卡片失败: ' + err.message) } }
}
onUnmounted(() => { cardRequest++ })
function openResolution(row) { resolutionTask.value = row; Object.assign(resolution, { outcome: '', note: '' }); resolutionVisible.value = true }
async function saveResolution() {
  if (saving.value || !resolution.outcome || !resolution.note.trim()) return
  saving.value = true
  try { const task = await resolveScheduledSms(resolutionTask.value.id, { ...resolution, note: resolution.note.trim() }); resolutionVisible.value = false; if (detailTask.value?.id === task.id) detailTask.value = task; ElMessage.success('核查结果已记录'); await load() }
  catch (err) { ElMessage.error('处理失败: ' + err.message) }
  finally { saving.value = false }
}

async function toggleTask(row) {
  toggleLoadingId.value = row.id
  try {
    await updateScheduledSms(row.id, { enabled: row.enabled })
    ElMessage.success(row.enabled ? '任务已启用' : '任务已停用')
  } catch (err) {
    row.enabled = !row.enabled
    ElMessage.error('更新失败: ' + err.message)
  } finally {
    toggleLoadingId.value = null
  }
}

async function runNow(row) {
  try {
    await ElMessageBox.confirm(`立即发送任务 "${row.name}"？${row.execution_mode === 'device' ? '本次额外发送，不改变设备上的保号周期。' : ''}`, '确认发送', {
      confirmButtonText: '发送',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    const res = await runScheduledSmsNow(row.id)
    if (res.ok) {
      commandTracker.track(res.command)
    } else {
      ElMessage.error('下发失败: ' + (res.command?.publish_error || 'MQTT 未连接'))
    }
    load()
  } catch (err) {
    ElMessage.error('发送失败: ' + err.message)
  }
}

async function syncDevice(row) {
  try {
    const res = await syncScheduledSmsToDevice(row.device_id)
    if (res.ok) {
      commandTracker.track(res.command)
    } else {
      ElMessage.warning('设备当前不可达，任务已标记待同步；设备上线后会自动补发')
    }
    await load()
  } catch (err) {
    ElMessage.error('同步失败: ' + err.message)
  }
}

function isSyncPending(row) {
  return Boolean(row.sync_pending ?? row.device_sync_pending ?? row.schedule_sync_pending)
}

async function removeTask(row) {
  try {
    await ElMessageBox.confirm(`删除任务 "${row.name}"？`, '确认删除', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteScheduledSms(row.id)
    ElMessage.success('任务已删除')
    if (tasks.value.length === 1 && currentPage.value > 1) currentPage.value--
    load()
  } catch (err) {
    ElMessage.error('删除失败: ' + err.message)
  }
}

watch(
  () => taskForm.device_id,
  () => {
    if (dialogVisible.value) loadCards()
    if (!currentSimOptions.value.some((opt) => opt.value === taskForm.sim_id)) {
      taskForm.sim_id = 0
    }
  }
)
</script>
