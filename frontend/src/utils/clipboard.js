import { ElMessage } from 'element-plus'
export async function copyText(value) {
  if (value === null || value === undefined || value === '') return
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(String(value))
    else {
      const input = document.createElement('textarea')
      input.value = String(value)
      input.style.position = 'fixed'
      input.style.opacity = '0'
      document.body.appendChild(input)
      const focused = document.activeElement
      try {
        input.select()
        if (!document.execCommand('copy')) throw new Error('浏览器不支持复制')
      } finally {
        input.remove()
        focused?.focus()
      }
    }
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败，请选择文本手动复制')
  }
}
