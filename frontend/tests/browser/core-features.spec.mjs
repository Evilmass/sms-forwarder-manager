import { test, expect } from '@playwright/test'
import { installApi } from './fixtures.mjs'

test('SIM details edit and bounded priority use selected card and track unknown result', async ({ page }) => {
  const state = await installApi(page)
  state.commandStatus = 'unknown'
  await page.goto('/#/sim-cards')
  await page.locator('.desktop-table').getByRole('button', { name: '详情', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText(state.cards[0].iccid, { exact: true })).toBeVisible()
  await dialog.getByRole('textbox', { name: '卡片名称' }).fill('已修改卡片')
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await expect.poll(() => state.cards[0].alias).toBe('已修改卡片')
  await page.locator('.desktop-table').getByRole('button', { name: '优先收信', exact: true }).click()
  await dialog.getByText('10 分钟', { exact: true }).click()
  await dialog.getByRole('button', { name: '开始优先收信' }).click()
  await expect.poll(() => state.calls.find((call) => call.body?.command === 'prioritize_sim')?.body.args).toEqual({ sim_id: 0, expected_iccid: state.cards[0].iccid, duration_seconds: 600 })
  await expect(page.getByText(/结果不确定/).first()).toBeVisible()
})

test('editing task name preserves the cycle and compensation progress', async ({ page }) => {
  const state = await installApi(page)
  await page.goto('/#/scheduled-sms')
  await page.locator('.desktop-table').getByRole('button', { name: '编辑', exact: true }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('textbox', { name: '任务名', exact: true }).fill('保号任务新名称')
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await expect.poll(() => state.calls.find((call) => call.path === '/api/scheduled-sms/1' && call.method === 'PATCH')?.body).toEqual({ name: '保号任务新名称' })
})

test('changing the executor waits for explicit migration confirmation', async ({ page }) => {
  const state = await installApi(page)
  await page.goto('/#/scheduled-sms')
  await page.locator('.desktop-table').getByRole('button', { name: '编辑', exact: true }).first().click()
  const dialog = page.getByRole('dialog', { name: '编辑任务', exact: true })
  await dialog.getByText('管理端', { exact: true }).click()
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('确认任务迁移', { exact: true })).toBeVisible()
  expect(state.calls.some((call) => call.path === '/api/scheduled-sms/1' && call.method === 'PATCH')).toBeFalsy()
  await page.getByRole('button', { name: '确认绑定', exact: true }).click()
  await expect.poll(() => state.calls.find((call) => call.path === '/api/scheduled-sms/1' && call.method === 'PATCH')?.body).toEqual({ execution_mode: 'backend' })
})

test('unknown task requires explicit conclusion and evidence on mobile', async ({ page }) => {
  const state = await installApi(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/scheduled-sms')
  await page.getByRole('button', { name: '管理端执行计划', exact: true }).click()
  await page.getByRole('button', { name: '核查执行结果', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '核查执行结果', exact: true })
  await expect(dialog.getByRole('button', { name: '确认处理' })).toBeDisabled()
  await dialog.locator('.el-select').click()
  await page.getByRole('option', { name: '已确认未发送，重新安排' }).click()
  await dialog.getByRole('textbox', { name: '核查依据' }).fill('已核对设备发送记录，未提交发送')
  await dialog.getByRole('button', { name: '确认处理' }).click()
  await expect.poll(() => state.calls.find((call) => call.path.endsWith('/resolve'))?.body).toEqual({ outcome: 'not_sent', note: '已核对设备发送记录，未提交发送' })
  expect(state.calls.filter((call) => call.body?.command === 'send_sms')).toHaveLength(0)
})
