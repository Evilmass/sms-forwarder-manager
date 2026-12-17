<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>短信记录</h2>
        <p class="page-description">阅读每一条消息，追踪每一次收发。</p>
      </div>
      <div class="header-actions">
        <span class="count-pill"><strong>{{ total }}</strong>条记录</span>
        <el-button :icon="Download" :loading="exporting" @click="exportSms">导出 CSV</el-button>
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
        <el-form-item label="手机号"
          ><el-input
            v-model="filterForm.phone"
            placeholder="发送方或接收方"
            clearable
            @change="handleFilter"
        /></el-form-item>
        <el-form-item label="短信内容"
          ><el-input
            v-model="filterForm.content"
            placeholder="搜索正文"
            clearable
            @change="handleFilter"
        /></el-form-item>
        <el-form-item class="filter-actions"
          ><el-button type="primary" @click="handleFilter">查询</el-button
          ><el-button @click="resetFilters">重置</el-button
          ><el-button text @click="advanced = !advanced">{{
            advanced ? '收起筛选' : '更多筛选'
          }}</el-button></el-form-item
        >
        <template v-if="advanced">
          <el-form-item label="时间范围" class="date-filter"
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
          <el-form-item label="运营商"
            ><el-select
              v-model="filterForm.carrier"
              clearable
              placeholder="全部"
              @change="handleFilter"
              ><el-option label="中国移动" value="中国移动" /><el-option
                label="中国联通"
                value="中国联通" /><el-option label="中国电信" value="中国电信" /></el-select
          ></el-form-item>
          <el-form-item label="短信状态"
            ><el-select
              v-model="filterForm.status"
              clearable
              placeholder="全部"
              @change="handleFilter"
              ><el-option
                v-for="status in ['received', 'sent', 'success', 'failed', 'pending', 'unknown']"
                :key="status"
                :value="status"
                :label="statusPresentation(status).label" /></el-select
          ></el-form-item>
        </template>
      </el-form>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="smsList" class="desktop-table" empty-text="暂无短信记录">
        <el-table-column label="短信正文" min-width="230"
          ><template #default="{ row }"
            ><button class="text-button message-preview" @click="detailSMS = row">
              {{ row.content || '—' }}
            </button>
            <div class="record-meta">
              <span>{{ formatTime(row.created_at) }}</span
              ><span>{{
                row.direction === 'inbound'
                  ? '接收'
                  : row.direction === 'outbound'
                    ? '发送'
                    : '方向未知'
              }}</span>
            </div></template
          ></el-table-column
        >
        <el-table-column label="发送方 / 接收方" min-width="142"
          ><template #default="{ row }"
            ><div class="text-small">
              <span class="direction-label">发</span
              ><button class="copy-value" @click="copyText(row.sender)">
                {{ row.sender || '—' }}
              </button>
            </div>
            <div class="text-small">
              <span class="direction-label">收</span
              ><button class="copy-value" @click="copyText(row.receiver)">
                {{ row.receiver || '—' }}
              </button>
            </div></template
          ></el-table-column
        >
        <el-table-column label="设备" min-width="126"
          ><template #default="{ row }"
            ><DeviceIdentity
              :device-id="row.device_id"
              :alias="getDeviceAlias(row.device_id)"
            /><span class="muted text-small">{{ formatSimSlot(row.sim_id) }}</span></template
          ></el-table-column
        >
        <el-table-column label="状态" min-width="90"
          ><template #default="{ row }"><StatusBadge :status="row.status" /></template
        ></el-table-column>
        <el-table-column width="60"
          ><template #default="{ row }"
            ><el-button text size="small" type="primary" @click="detailSMS = row"
              >详情</el-button
            ></template
          ></el-table-column
        >
      </el-table>
      <div class="mobile-records">
        <div
          v-for="(row, index) in smsList"
          :key="row.id || row.message_id || index"
          class="record-card"
        >
          <div class="record-top">
            <div>
              <div class="record-title">
                {{ row.direction === 'outbound' ? row.receiver : row.sender }}
              </div>
              <span class="muted text-small">{{
                row.direction === 'inbound' ? '接收短信' : '发送短信'
              }}</span>
            </div>
            <StatusBadge :status="row.status" />
          </div>
          <button class="text-button message-preview" @click="detailSMS = row">
            {{ row.content || '—' }}
          </button>
          <div class="record-meta">
            <span>{{ getDeviceAlias(row.device_id) || row.device_id }}</span
            ><span>{{ formatSimSlot(row.sim_id) }}</span>
          </div>
          <div class="record-meta">
            <span>{{ formatTime(row.created_at) }}</span>
          </div>
          <div class="row-actions">
            <el-button text type="primary" size="small" @click="detailSMS = row">查看全文</el-button
            ><el-button text size="small" @click="copyText(row.content)">复制正文</el-button>
          </div>
        </div>
        <el-empty v-if="!loading && !smsList.length" description="暂无短信记录" :image-size="70" />
      </div>
      <ListPagination
        v-model:page="currentPage"
        v-model:size="pageSize"
        :total="total"
        @page-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </div>
    <SmsDetails
      :model-value="Boolean(detailSMS)"
      :record="detailSMS"
      :alias="getDeviceAlias(detailSMS?.device_id)"
      @update:model-value="!$event && (detailSMS = null)"
    />
  </div>
</template>

<script setup>
import { inject, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElTable, ElTableColumn, ElDatePicker } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/date-picker/style/css'
import DeviceIdentity from '../components/DeviceIdentity.vue'
import StatusBadge from '../components/StatusBadge.vue'
import SmsDetails from '../components/SmsDetails.vue'
import ListPagination from '../components/ListPagination.vue'
import { copyText } from '../utils/clipboard.js'
import { statusPresentation } from '../utils/status.js'
const detailSMS = ref(null)
const advanced = ref(false)
const route = useRoute()
const acknowledgeSmsAlerts = inject('acknowledgeSmsAlerts', () => {})
let pendingReadCursor = Number(route.query.new_sms) || 0
import { Download } from '@element-plus/icons-vue'
import { getSMS, downloadDataCsv } from '../api'
import { usePagedList, buildListParams } from '../composables/usePagedList'
import { formatTime, formatSimSlot, deviceDisplayLabel } from '../utils/format'

const filterForm = reactive({
  device_id: null,
  timeRange: null,
  phone: '',
  carrier: '',
  status: '',
  content: '',
})

const {
  items: smsList,
  loading,
  currentPage,
  pageSize,
  total,
  appliedFilters,
  devices: deviceList,
  getDeviceAlias,
  applyFilters: handleFilter,
  changePage: handlePageChange,
  changeSize: handleSizeChange,
  resetFilters,
} = usePagedList({
  fetcher: getSMS,
  filters: filterForm,
  loadDevices: true,
  errorMessage: '加载失败',
  onLoaded() {
    if (pendingReadCursor && currentPage.value === 1
      && Object.values(appliedFilters.value).every((value) => !value)) {
      acknowledgeSmsAlerts(pendingReadCursor)
      pendingReadCursor = 0
    }
  },
})

// 点击全局提醒时回到未筛选的第一页；列表加载失败时保留提醒。
watch(() => route.query.new_sms, (value) => {
  pendingReadCursor = Number(value) || 0
  if (pendingReadCursor) void resetFilters()
})

// ==================== 导出 ====================
// 导出当前筛选条件下的全部短信记录（CSV），与列表筛选条件保持一致
const exporting = ref(false)

function buildExportParams() {
  const { page, page_size, ...params } = buildListParams(appliedFilters.value)
  return params
}

async function exportSms() {
  exporting.value = true
  try {
    await downloadDataCsv('sms', buildExportParams())
    ElMessage.success('短信记录 CSV 已开始下载')
  } catch (err) {
    ElMessage.error('导出失败：' + err.message)
  } finally {
    exporting.value = false
  }
}
</script>
