<template>
  <div class="login-wrapper">
    <div class="login-shell">
      <section class="login-welcome">
        <div class="login-brand">
          <span class="login-brand-icon"
            ><el-icon :size="23"><Message /></el-icon></span
          >SMS Cluster
        </div>
        <div class="welcome-copy">
          <span class="welcome-caption">设备与短信工作台</span>
          <h1>连接每台设备，<br />不错过重要消息。</h1>
          <p>短信收发、定时保号与通知，<br />在一个清晰的工作空间里完成。</p>
        </div>
        <div class="welcome-footer">简单连接 · 有序管理</div>
      </section>
      <section class="login-card">
        <span class="login-eyebrow">WELCOME BACK</span>
        <h2>登录工作台</h2>
        <p class="login-subtitle">使用你的管理账号继续。</p>
        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          label-position="top"
          size="large"
          @submit.prevent="handleLogin"
        >
          <el-form-item label="用户名" prop="username"
            ><el-input
              v-model="form.username"
              placeholder="请输入用户名"
              :prefix-icon="User"
              autocomplete="username"
          /></el-form-item>
          <el-form-item label="密码" prop="password"
            ><el-input
              v-model="form.password"
              type="password"
              placeholder="请输入密码"
              :prefix-icon="Lock"
              show-password
              autocomplete="current-password"
          /></el-form-item>
          <p v-if="errorMsg" class="login-error" role="alert">{{ errorMsg }}</p>
          <el-button
            native-type="submit"
            type="primary"
            :loading="loading"
            :disabled="blockedSeconds > 0"
            class="login-btn"
            >{{
              loading
                ? '登录中...'
                : blockedSeconds > 0
                  ? '请等待 ' + blockedSeconds + ' 秒'
                  : '登录'
            }}</el-button
          >
        </el-form>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Lock, Message, User } from '@element-plus/icons-vue'
import { login, setToken } from '../api'
import axios from 'axios'

const router = useRouter()
const route = useRoute()

const formRef = ref(null)
const loading = ref(false)
const errorMsg = ref('')
const blockedSeconds = ref(0)
let countdownTimer = null
let disposed = false
onUnmounted(() => {
  disposed = true
  clearInterval(countdownTimer)
})

const form = reactive({
  username: '',
  password: '',
})

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

function startCountdown(seconds) {
  blockedSeconds.value = seconds
  clearInterval(countdownTimer)
  countdownTimer = setInterval(() => {
    blockedSeconds.value--
    if (blockedSeconds.value <= 0) {
      clearInterval(countdownTimer)
      countdownTimer = null
      errorMsg.value = ''
    }
  }, 1000)
}

async function handleLogin() {
  if (loading.value || blockedSeconds.value > 0 || disposed) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  errorMsg.value = ''

  try {
    const data = await login(form.username, form.password)
    if (disposed) return
    setToken(data.auth_token)
    ElMessage.success('登录成功')
    clearInterval(countdownTimer)
    // 跳转到登录前访问的页面，仅允许站内相对路径，默认为仪表盘
    const rawRedirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    const redirect = rawRedirect.startsWith('/') && !rawRedirect.startsWith('//')
      ? rawRedirect
      : '/dashboard'
    router.push(redirect)
  } catch (err) {
    if (disposed) return
    if (axios.isAxiosError(err) && err.response?.status === 429) {
      // 触发限流封禁，提取剩余秒数
      const detail = err.response?.data?.detail || ''
      const match = detail.match(/(\d+)\s*seconds?/)
      const remaining = match ? parseInt(match[1], 10) : 60
      startCountdown(remaining)
      errorMsg.value = `尝试次数过多，请等待 ${remaining} 秒后再试`
    } else {
      errorMsg.value = err.message || '登录失败，请检查用户名和密码'
    }
  } finally {
    loading.value = false
  }
}
</script>
<style scoped>
.login-wrapper {
  grid-template-columns: minmax(0, 1fr);
  min-height: 100dvh;
  padding: 40px;
  display: grid;
  place-items: center;
  background:
    radial-gradient(900px 500px at 15% 0%, #dcefeb 0%, transparent 60%),
    radial-gradient(700px 420px at 100% 100%, #e4f1ee 0%, transparent 60%),
    #f3f6f5;
}
.login-shell {
  width: 100%;
  max-width: 960px;
  min-width: 0;
  display: grid;
  grid-template-columns: 1.05fr 1fr;
  min-height: 560px;
  border-radius: 24px;
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--color-border);
  box-shadow:
    0 1px 2px rgba(16, 48, 44, 0.04),
    0 40px 80px -32px rgba(16, 48, 44, 0.28);
}
/* 品牌面板：浅青渐变 + 点阵 + 同心环。 */
.login-welcome {
  background: linear-gradient(155deg, #e9f5f2 0%, #d4ebe6 100%);
  padding: 44px;
  display: flex;
  flex-direction: column;
  position: relative;
  overflow: hidden;
}
.login-welcome::before {
  content: '';
  position: absolute;
  inset: 0;
  background-image: radial-gradient(rgba(14, 124, 116, 0.14) 1px, transparent 1px);
  background-size: 18px 18px;
  -webkit-mask-image: linear-gradient(180deg, transparent 0%, #000 70%);
  mask-image: linear-gradient(180deg, transparent 0%, #000 70%);
  pointer-events: none;
}
.login-welcome::after {
  content: '';
  position: absolute;
  width: 340px;
  height: 340px;
  border: 1px solid #bcdcd5;
  border-radius: 50%;
  right: -140px;
  bottom: -130px;
  box-shadow:
    0 0 0 48px rgba(188, 220, 213, 0.35),
    0 0 0 96px rgba(188, 220, 213, 0.18);
  pointer-events: none;
}
.login-brand {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.3px;
  color: var(--color-ink);
}
.login-brand-icon {
  width: 38px;
  height: 38px;
  display: grid;
  place-items: center;
  border-radius: 11px;
  color: #fff;
  background: linear-gradient(135deg, #14968c 0%, #0b635d 100%);
  box-shadow:
    0 8px 20px -8px rgba(14, 124, 116, 0.6),
    inset 0 1px 0 rgba(255, 255, 255, 0.25);
}
.welcome-copy {
  margin-top: 84px;
  position: relative;
  z-index: 1;
}
.welcome-caption {
  display: inline-block;
  font-size: 12px;
  color: var(--color-primary);
  letter-spacing: 1px;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid #c7e0dc;
}
.welcome-copy h1 {
  font-size: 30px;
  line-height: 1.55;
  letter-spacing: -0.6px;
  font-weight: 700;
  margin: 18px 0 16px;
  color: var(--color-ink);
}
.welcome-copy p {
  font-size: 14px;
  line-height: 1.9;
  color: #4f6a64;
}
.welcome-footer {
  font-size: 12px;
  letter-spacing: 1px;
  color: #6f8a84;
  margin-top: auto;
  position: relative;
  z-index: 1;
}
.login-card {
  padding: 72px 52px;
  align-self: center;
}
.login-eyebrow {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 2px;
  color: var(--color-primary);
}
.login-card h2 {
  font-size: 26px;
  letter-spacing: -0.5px;
  margin: 8px 0 6px;
  font-weight: 700;
}
.login-subtitle {
  font-size: 13px;
  color: var(--color-muted);
  margin-bottom: 32px;
}
.login-card :deep(.el-form-item__label) {
  font-size: 12px;
  color: #3d5550;
}
.login-btn {
  width: 100%;
  height: 44px;
  margin-top: 12px;
  font-size: 14px;
  letter-spacing: 1px;
  border: 0;
  background: linear-gradient(135deg, #14968c 0%, #0b635d 100%);
  box-shadow: 0 10px 24px -12px rgba(14, 124, 116, 0.75);
}
.login-btn:hover,
.login-btn:focus-visible {
  filter: brightness(1.06);
}
.login-btn.is-disabled {
  filter: none;
  opacity: 0.6;
}
.login-error {
  font-size: 12px;
  color: var(--el-color-danger);
  margin: 12px 0 0;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--el-color-danger-light-9);
  overflow-wrap: anywhere;
}
@media (max-width: 767px) {
  .login-wrapper {
    padding: 20px;
  }
  .login-shell {
    display: block;
    min-height: 0;
    border-radius: 18px;
  }
  .login-welcome {
    padding: 24px 28px;
  }
  .welcome-copy,
  .welcome-footer {
    display: none;
  }
  .login-card {
    padding: 32px 28px 40px;
  }
  .login-card h2 {
    font-size: 24px;
  }
}
</style>
