<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>通知渠道</h2>
        <p class="page-description">让重要消息，抵达合适的地方。</p>
      </div>
      <div class="header-actions">
        <span class="count-pill"><strong>{{ filteredChannels.length }}</strong>个渠道</span>
        <el-button type="primary" :icon="Plus" @click="openCreate">添加渠道</el-button>
      </div>
    </div>
    <div class="content-card filter-card">
      <el-form label-position="top" class="filter-form">
        <el-form-item label="适用设备"
          ><el-select
            v-model="filterDevice"
            clearable
            filterable
            placeholder="全部渠道"
            :loading="deviceLoading"
            ><el-option label="全局（所有设备）" value="__global__" /><el-option
              v-for="device in devices"
              :key="device.device_id"
              :label="deviceDisplayLabel(device)"
              :value="device.device_id" /></el-select
        ></el-form-item>
      </el-form>
    </div>
    <div class="content-card table-card" v-loading="loading">
      <el-table :data="filteredChannels" class="desktop-table" empty-text="暂无通知渠道">
        <el-table-column label="渠道" min-width="128"
          ><template #default="{ row }"
            ><button class="text-button record-title" @click="detailChannel = row">
              {{ row.name }}
            </button>
            <div class="muted text-small">{{ typeLabel(row.type) }}</div></template
          ></el-table-column
        >
        <el-table-column label="启用" width="65"
          ><template #default="{ row }"
            ><el-switch
              :model-value="Boolean(row.enabled)"
              :aria-label="row.name + '启用状态'"
              :loading="toggleLoadingId === row.id"
              size="small"
              @change="(value) => toggleChannel(row, value)" /></template
        ></el-table-column>
        <el-table-column label="适用设备" min-width="112"
          ><template #default="{ row }"
            ><span class="text-small">{{
              row.device_id ? getDeviceDisplay(row.device_id) : '全局 · 所有设备'
            }}</span></template
          ></el-table-column
        >
        <el-table-column label="触发事件" min-width="140"
          ><template #default="{ row }"
            ><button class="text-button text-small" @click="detailChannel = row">
              {{ eventSummary(row) }}
            </button></template
          ></el-table-column
        >
        <el-table-column label="配置状态" width="87"
          ><template #default="{ row }"
            ><el-tag :type="secretState(row).type" size="small">{{
              secretState(row).text
            }}</el-tag></template
          ></el-table-column
        >
        <el-table-column label="操作" width="138"
          ><template #default="{ row }"
            ><div class="row-actions">
              <el-button link type="primary" size="small" @click="editChannel(row)">编辑</el-button
              ><el-button
                link
                size="small"
                :disabled="secretState(row).invalid"
                :loading="testingId === row.id"
                @click="testChannel(row)"
                >测试</el-button
              ><el-dropdown trigger="click"
                ><el-button link size="small">更多</el-button
                ><template #dropdown
                  ><el-dropdown-menu
                    ><el-dropdown-item @click="detailChannel = row">查看详情</el-dropdown-item
                    ><el-dropdown-item divided @click="removeChannel(row)"
                      ><span class="error-text">删除渠道</span></el-dropdown-item
                    ></el-dropdown-menu
                  ></template
                ></el-dropdown
              >
            </div></template
          ></el-table-column
        >
      </el-table>
      <div class="mobile-records">
        <div v-for="row in filteredChannels" :key="row.id" class="record-card">
          <div class="record-top">
            <div>
              <div class="record-title">{{ row.name }}</div>
              <span class="muted text-small">{{ typeLabel(row.type) }}</span>
            </div>
            <el-switch
              :model-value="Boolean(row.enabled)"
              :aria-label="row.name + '启用状态'"
              :loading="toggleLoadingId === row.id"
              @change="(value) => toggleChannel(row, value)"
            />
          </div>
          <div class="text-small">
            {{ row.device_id ? getDeviceDisplay(row.device_id) : '全局 · 所有设备' }}
          </div>
          <div class="record-meta">{{ eventSummary(row) }}</div>
          <div class="record-meta">
            <el-tag :type="secretState(row).type" size="small">{{ secretState(row).text }}</el-tag>
          </div>
          <div class="row-actions">
            <el-button text type="primary" size="small" @click="editChannel(row)">编辑</el-button
            ><el-button
              text
              size="small"
              :disabled="secretState(row).invalid"
              :loading="testingId === row.id"
              @click="testChannel(row)"
              >测试</el-button
            ><el-dropdown trigger="click"
              ><el-button text size="small">更多操作</el-button
              ><template #dropdown
                ><el-dropdown-menu
                  ><el-dropdown-item @click="detailChannel = row">查看详情</el-dropdown-item
                  ><el-dropdown-item divided @click="removeChannel(row)"
                    >删除渠道</el-dropdown-item
                  ></el-dropdown-menu
                ></template
              ></el-dropdown
            >
          </div>
        </div>
        <el-empty
          v-if="!loading && !filteredChannels.length"
          description="暂无通知渠道"
          :image-size="70"
        />
      </div>
    </div>
    <DetailDrawer
      :model-value="Boolean(detailChannel)"
      title="渠道详情"
      @update:model-value="!$event && (detailChannel = null)"
    >
      <template v-if="detailChannel">
        <div class="detail-heading">
          <h3>{{ detailChannel.name }}</h3>
          <el-tag :type="secretState(detailChannel).type">{{
            secretState(detailChannel).text
          }}</el-tag>
        </div>
        <dl class="detail-grid">
          <div>
            <dt>类型</dt>
            <dd>{{ typeLabel(detailChannel.type) }}</dd>
          </div>
          <div>
            <dt>适用设备</dt>
            <dd>
              {{ detailChannel.device_id ? getDeviceDisplay(detailChannel.device_id) : '所有设备' }}
            </dd>
          </div>
        </dl>
        <section class="detail-section">
          <h3>触发事件</h3>
          <div class="inline-group">
            <el-tag v-for="event in channelEvents(detailChannel)" :key="event" size="small">{{
              eventLabel(event)
            }}</el-tag>
          </div>
        </section>
        <section class="detail-section">
          <h3>配置摘要</h3>
          <div class="message-body">{{ summarizeConfig(detailChannel) }}</div>
        </section>
      </template>
    </DetailDrawer>
    <el-dialog
      v-model="showForm"
      :title="editingId ? '编辑渠道' : '添加渠道'"
      width="700px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <el-alert
        class="security-alert"
        title="敏感配置将加密保存"
        type="info"
        :closable="false"
        show-icon
        description="新建渠道会优先使用 .env 默认值；未配置时可直接填写。已保存的敏感值只显示掩码。"
      />

      <el-form :model="form" label-position="top">
        <h3 class="form-section-title">基本信息</h3>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" maxlength="80" placeholder="如：企业微信通知、管理员邮件" />
        </el-form-item>
        <el-form-item label="类型" required>
          <el-select v-model="form.type" filterable style="width: 100%" @change="onTypeChange">
            <el-option
              v-for="type in channelTypes"
              :key="type.value"
              :label="type.label"
              :value="type.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item label="关联设备">
          <el-select
            v-model="form.device_id"
            filterable
            clearable
            placeholder="留空表示全局"
            style="width: 100%"
          >
            <el-option
              v-for="device in devices"
              :key="device.device_id"
              :label="deviceDisplayLabel(device)"
              :value="device.device_id"
            />
          </el-select>
          <div class="field-hint">留空对所有设备生效；选择设备后仅接收该设备的通知。</div>
        </el-form-item>
        <h3 class="form-section-title">触发条件</h3>
        <el-form-item label="触发事件">
          <el-select
            v-model="form.events"
            multiple
            clearable
            collapse-tags
            placeholder="留空表示全部事件"
            style="width: 100%"
          >
            <el-option
              v-for="event in eventOptions"
              :key="event.value"
              :label="event.label"
              :value="event.value"
            />
          </el-select>
          <div class="field-hint">留空表示订阅全部支持的通知事件。</div>
        </el-form-item>

        <el-form-item v-if="!editingId" label="从全局复制">
          <el-select
            v-model="copyFromId"
            clearable
            placeholder="可选"
            style="width: 100%"
            :loading="globalChannelsLoading"
            @change="copyFromGlobal"
          >
            <el-option
              v-for="channel in globalChannels"
              :key="channel.id"
              :label="`[${typeLabel(channel.type)}] ${channel.name}`"
              :value="channel.id"
            />
          </el-select>
        </el-form-item>

        <h3 class="form-section-title">渠道参数</h3>
        <el-form-item
          v-for="field in currentFields"
          :key="field.key"
          :label="field.label"
          :required="field.required"
        >
          <template v-if="field.type === 'secret'">
            <el-input
              v-model="form.fields[field.key]"
              type="password"
              show-password
              :placeholder="secretPlaceholder(field.key, field)"
            />
          </template>
          <template v-else-if="field.type === 'secretHeaders'">
            <el-input
              v-model="form.fields[field.key]"
              type="textarea"
              :rows="3"
              :placeholder="field.placeholder"
            />
            <div class="field-hint">填写 Header JSON，所有 Header 值都会加密保存。</div>
          </template>
          <el-input
            v-else-if="field.type === 'text'"
            v-model="form.fields[field.key]"
            :placeholder="field.placeholder"
          />
          <el-input-number
            v-else-if="field.type === 'number'"
            v-model="form.fields[field.key]"
            controls-position="right"
            style="width: 100%"
          />
          <el-select
            v-else-if="field.type === 'select'"
            v-model="form.fields[field.key]"
            style="width: 100%"
          >
            <el-option
              v-for="option in field.options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
          <el-switch v-else-if="field.type === 'switch'" v-model="form.fields[field.key]" />
          <div v-if="field.defaultEnv || form.configured[field.key]" class="env-status">
            <el-tag :type="fieldStatus(field.key).type" size="small" effect="plain">
              {{ fieldStatus(field.key).text }}
            </el-tag>
            <span v-if="fieldStatus(field.key).detail">{{ fieldStatus(field.key).detail }}</span>
          </div>
          <div v-if="field.hint" class="field-hint">{{ field.hint }}</div>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="showForm = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveChannel">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import {
  createNotification,
  deleteNotification,
  getGlobalNotifications,
  getNotificationDefaults,
  getNotifications,
  testNotification,
  updateNotification,
} from '../api'
import { usePageData } from '../composables/usePageData.js'
import { ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import DetailDrawer from '../components/DetailDrawer.vue'
const detailChannel = ref(null)
const toggleLoadingId = ref(null)
import { useDevices } from '../composables/useDevices'
import { deviceDisplayLabel } from '../utils/format'
import {
  channelFields,
  channelTypes,
  defaultFields,
  eventOptions,
} from '../constants/notificationChannels'

function newChannelFields(type) {
  return { ...(defaultFields[type] || {}) }
}

const channels = ref([])
const showForm = ref(false)
const saving = ref(false)
const testingId = ref(null)
const editingId = ref(null)
const { devices, refreshDevices } = useDevices()
const deviceLoading = ref(false)
const filterDevice = ref('')
const globalChannels = ref([])
const globalChannelsLoading = ref(false)
const copyFromId = ref(null)
let globalChannelsGeneration = 0

const form = ref(emptyForm())

const currentFields = computed(() => channelFields[form.value.type] || [])
const filteredChannels = computed(() => {
  if (!filterDevice.value) return channels.value
  if (filterDevice.value === '__global__')
    return channels.value.filter((channel) => !channel.device_id)
  return channels.value.filter((channel) => channel.device_id === filterDevice.value)
})

function emptyForm() {
  return {
    name: '',
    type: 'feishu',
    enabled: false,
    device_id: '',
    events: eventOptions.map((item) => item.value),
    fields: newChannelFields('feishu'),
    configured: {},
  }
}

function typeLabel(type) {
  return channelTypes.find((item) => item.value === type)?.label || type
}

function eventLabel(event) {
  return eventOptions.find((item) => item.value === event)?.label || event
}

function getDeviceDisplay(deviceId) {
  const device = devices.value.find((item) => item.device_id === deviceId)
  return device ? deviceDisplayLabel(device) : deviceId
}

function parseObject(value, fallback = {}) {
  if (value && typeof value === 'object') return value
  try {
    return value ? JSON.parse(value) : fallback
  } catch {
    return fallback
  }
}

function channelConfig(row) {
  const config = { ...parseObject(row.config || row.config_json, {}) }
  if (['feishu', 'dingding', 'wecom', 'gotify'].includes(row.type)) {
    config.url ??= config.webhook
  }
  if (row.type === 'smtp') {
    config.to ??= config.mail_to
    config.from ??= config.mail_from
    config.ssl ??= config.tls_enable
  }
  if (row.type === 'vocechat') {
    config.server_url ??= config.server
  }
  return config
}

function channelEvents(row) {
  const value = row.events ?? row.events_json
  const parsed = Array.isArray(value) ? value : parseObject(value, [])
  return Array.isArray(parsed) && parsed.length ? parsed : eventOptions.map((item) => item.value)
}

function configToForm(type, config) {
  const fields = { ...(defaultFields[type] || {}) }
  const configured = {}
  for (const definition of channelFields[type] || []) {
    const value = config[definition.key]
    if (value === undefined || value === null) continue
    if (definition.type === 'secret') {
      fields[definition.key] = ''
      configured[definition.key] = {
        configured: value?.configured === true,
        masked: value?.masked || '',
        source: 'database',
      }
    } else if (definition.type === 'secretHeaders') {
      const entries = Object.entries(value || {})
      fields[definition.key] = ''
      configured[definition.key] = {
        configured: entries.length > 0 && entries.every(([, item]) => item?.configured === true),
        masked: entries.map(([name, item]) => `${name}: ${item?.masked || '********'}`).join(', '),
        source: 'database',
      }
    } else {
      fields[definition.key] = value
    }
  }
  return { fields, configured }
}

function fieldsToConfig() {
  const config = {}
  for (const definition of currentFields.value) {
    let value = form.value.fields[definition.key]
    if (definition.type === 'secret') {
      value = String(value || '').trim()
      if (!value) {
        if (
          !editingId.value &&
          definition.required &&
          form.value.configured[definition.key]?.configured !== true
        ) {
          throw new Error(`${definition.label}未配置，请手动填写`)
        }
        continue
      }
      config[definition.key] = value
      continue
    }
    if (definition.type === 'secretHeaders') {
      if (!String(value || '').trim()) {
        continue
      }
      let headers
      try {
        headers = JSON.parse(value)
      } catch {
        throw new Error('Header 配置不是合法 JSON')
      }
      if (!headers || Array.isArray(headers) || typeof headers !== 'object') {
        throw new Error('Header 配置必须是 JSON 对象')
      }
      Object.entries(headers).forEach(([name, headerValue]) => {
        if (!name || typeof headerValue !== 'string' || !headerValue.trim()) {
          throw new Error(`Header ${name || '(空名称)'} 的值不能为空`)
        }
      })
      config[definition.key] = headers
      continue
    }
    if (value === '' || value === undefined || value === null) {
      if (definition.required) throw new Error(`请填写${definition.label}`)
      if (definition.type === 'switch') config[definition.key] = false
      else if (editingId.value) config[definition.key] = null
      continue
    }
    config[definition.key] = value
  }
  return config
}

function fieldStatus(key) {
  const state = form.value.configured[key]
  if (state?.configured === true) {
    return {
      type: 'success',
      text: state.source === 'database' ? '已保存' : '.env 已配置',
      detail: state.masked || '',
    }
  }
  if (state?.configured === false) {
    return { type: 'danger', text: '未配置', detail: state.env || '' }
  }
  return { type: 'info', text: '未配置', detail: '' }
}

function secretPlaceholder(key, field) {
  const state = form.value.configured[key]
  if (state?.configured) {
    return editingId.value
      ? `当前值 ${state.masked || '********'}，留空保持不变`
      : `.env 默认 ${state.masked || '********'}，留空直接使用`
  }
  return field.placeholder || '未配置，请手动填写'
}

function secretState(row) {
  const config = channelConfig(row)
  const secretFields = (channelFields[row.type] || []).filter((field) => field.type === 'secret')
  const states = []
  let invalid = false
  secretFields.forEach((field) => {
    const value = config[field.key]
    if (field.required && value?.configured !== true) invalid = true
    if (value) states.push(value)
  })
  Object.values(config.headers || {}).forEach((value) => states.push(value))
  if (states.some((value) => value?.configured === false)) invalid = true
  if (invalid) return { type: 'danger', text: '缺失', invalid: true }
  if (!states.length) return { type: 'info', text: '无需密钥', invalid: false }
  if (states.every((value) => value?.configured === true)) {
    return { type: 'success', text: '已配置', invalid: false }
  }
  return { type: 'info', text: '待检查', invalid: false }
}

function summarizeConfig(row) {
  const config = channelConfig(row)
  const parts = []
  for (const definition of channelFields[row.type] || []) {
    const value = config[definition.key]
    if (value === undefined || value === null || value === '') continue
    if (definition.type === 'secret') {
      parts.push(`${definition.label}: ${value?.masked || '未设置'}`)
    } else if (definition.type === 'secretHeaders') {
      const names = Object.entries(value).map(
        ([header, item]) => `${header}→${item?.masked || '********'}`
      )
      if (names.length) parts.push(`Headers: ${names.join(', ')}`)
    } else if (definition.type === 'switch') {
      parts.push(`${definition.label}: ${value ? '是' : '否'}`)
    } else {
      parts.push(`${definition.label}: ${String(value)}`)
    }
  }
  return parts.join(' | ') || '-'
}

function openCreate() {
  editingId.value = null
  copyFromId.value = null
  form.value = emptyForm()
  loadGlobalChannels()
  showForm.value = true
  loadDefaults(form.value.type)
}

function onTypeChange() {
  form.value.fields = newChannelFields(form.value.type)
  form.value.configured = {}
  copyFromId.value = null
  loadDefaults(form.value.type)
}

async function loadDefaults(type) {
  try {
    const result = await getNotificationDefaults(type)
    if (editingId.value || form.value.type !== type) return
    const defaults = result?.fields || {}
    for (const definition of channelFields[type] || []) {
      const state = defaults[definition.key] || {
        env: definition.defaultEnv,
        configured: false,
        sensitive: definition.type === 'secret' || definition.type === 'secretHeaders',
      }
      form.value.configured[definition.key] = { ...state, source: 'env' }
      if (!state.sensitive && state.configured) {
        form.value.fields[definition.key] = state.value
      }
    }
  } catch (err) {
    for (const definition of channelFields[type] || []) {
      form.value.configured[definition.key] = {
        env: definition.defaultEnv,
        configured: false,
        source: 'env',
      }
    }
    ElMessage.warning('读取通知默认配置失败：' + err.message)
  }
}

function fillFormFromChannel(row, keepName = true) {
  const converted = configToForm(row.type, channelConfig(row))
  form.value = {
    name: keepName ? row.name : form.value.name,
    type: row.type,
    enabled: Boolean(row.enabled),
    device_id: keepName ? row.device_id || '' : form.value.device_id,
    events: [...channelEvents(row)],
    fields: converted.fields,
    configured: converted.configured,
  }
}

function editChannel(row) {
  editingId.value = row.id
  fillFormFromChannel(row, true)
  showForm.value = true
}

function copyFromGlobal(channelId) {
  if (!channelId) return
  const source = [...channels.value, ...globalChannels.value].find(
    (channel) => channel.id === channelId
  )
  if (source) fillFormFromChannel(source, false)
}

async function loadGlobalChannels() {
  const generation = ++globalChannelsGeneration
  globalChannelsLoading.value = true
  try {
    const result = await getGlobalNotifications()
    if (generation !== globalChannelsGeneration) return
    globalChannels.value = Array.isArray(result) ? result : result.items || []
  } catch {
    if (generation === globalChannelsGeneration) {
      globalChannels.value = []
    }
  } finally {
    if (generation === globalChannelsGeneration) {
      globalChannelsLoading.value = false
    }
  }
}

async function toggleChannel(row, enabled) {
  if (toggleLoadingId.value !== null) return
  toggleLoadingId.value = row.id
  try {
    await updateNotification(row.id, { enabled })
    row.enabled = enabled
    ElMessage.success(enabled ? '渠道已启用' : '渠道已禁用')
  } catch (err) {
    ElMessage.error('操作失败：' + err.message)
  } finally {
    toggleLoadingId.value = null
  }
}

async function saveChannel() {
  if (saving.value) return
  if (!form.value.name.trim()) {
    ElMessage.warning('请输入渠道名称')
    return
  }

  let config
  try {
    config = fieldsToConfig()
  } catch (err) {
    ElMessage.warning(err.message)
    return
  }

  saving.value = true
  try {
    const payload = {
      name: form.value.name.trim(),
      type: form.value.type,
      enabled: Boolean(form.value.enabled),
      device_id: form.value.device_id || null,
      events: [...form.value.events],
      config,
    }
    if (editingId.value) {
      await updateNotification(editingId.value, payload)
      ElMessage.success('渠道已更新')
    } else {
      await createNotification(payload, copyFromId.value)
      ElMessage.success('渠道已创建')
    }
    showForm.value = false
    await load()
  } catch (err) {
    ElMessage.error('保存失败：' + err.message)
  } finally {
    saving.value = false
  }
}

async function removeChannel(row) {
  try {
    await ElMessageBox.confirm(`确定删除渠道 "${row.name}"？`, '确认删除', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await deleteNotification(row.id)
    ElMessage.success('渠道已删除')
    await load()
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

async function testChannel(row) {
  testingId.value = row.id
  try {
    await testNotification(row.id)
    ElMessage.success(`渠道 "${row.name}" 测试发送成功`)
  } catch (err) {
    ElMessage.error('测试失败：' + err.message)
  } finally {
    testingId.value = null
  }
}

const { load, loading } = usePageData(getNotifications, {
  paused: () =>
    showForm.value || saving.value || testingId.value !== null || toggleLoadingId.value !== null,
  onData(result) {
    channels.value = Array.isArray(result) ? result : result.items || []
  },
})
function eventSummary(row) {
  const events = channelEvents(row)
  if (events.length === eventOptions.length) return '全部事件'
  return (
    events.slice(0, 2).map(eventLabel).join('、') +
    (events.length > 2 ? ' 等 ' + events.length + ' 项' : '')
  )
}

async function refreshDeviceOptions() {
  deviceLoading.value = true
  try {
    await refreshDevices()
  } finally {
    deviceLoading.value = false
  }
}

onMounted(() => {
  refreshDeviceOptions().catch(() => {})
})

onUnmounted(() => {
  globalChannelsGeneration += 1
  globalChannelsLoading.value = false
})
</script>
