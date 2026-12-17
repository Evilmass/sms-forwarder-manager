import { test, expect } from '@playwright/test'
import { installApi } from './fixtures.mjs'

function receive(state, count = 1) {
  let id = Math.max(0, ...state.messages.map((item) => item.id))
  for (let i = 0; i < count; i++) state.messages.unshift({
    ...state.messages.find((item) => item.direction === 'inbound'),
    id: ++id, content: '新到的测试短信 ' + id,
  })
}

async function pollAlerts(page, state) {
  const before = state.calls.filter((call) => call.path === '/api/sms/updates').length
  await page.clock.fastForward(5100)
  await expect.poll(() => state.calls.filter((call) => call.path === '/api/sms/updates').length).toBeGreaterThan(before)
}

test('all pages receive alerts, title survives reload, viewing clears only after successful load', async ({ page }) => {
  const state = await installApi(page)
  await page.clock.install()
  await page.goto('/#/devices')
  await expect.poll(() => state.calls.some((call) => call.path === '/api/sms/updates')).toBeTruthy()
  await expect(page).toHaveTitle('SMS Cluster Manager')
  await expect(page.locator('.sms-arrival-notification')).toHaveCount(0)
  receive(state, 2)
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('(2 条新短信) SMS Cluster Manager')
  await expect(page.getByText('收到新短信', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: '2 条新短信，点击查看', exact: true })).toBeVisible()
  await expect(page).toHaveTitle('(2 条新短信) SMS Cluster Manager')
  state.failures.add('/api/sms')
  await page.getByRole('button', { name: '2 条新短信，点击查看', exact: true }).click()
  await expect(page).toHaveURL(/#\/sms\?new_sms=/)
  await expect(page.getByText(/刷新失败/)).toBeVisible()
  await expect(page).toHaveTitle('(2 条新短信) SMS Cluster Manager')
  state.failures.delete('/api/sms')
  await page.getByRole('button', { name: '2 条新短信，点击查看', exact: true }).click()
  await expect(page).toHaveTitle('SMS Cluster Manager')
  await expect(page.locator('.sms-alert-button')).toHaveCount(0)
})

test('alerts recover from outage and reset existing SMS filters on a 360px screen', async ({ page }) => {
  const state = await installApi(page)
  await page.setViewportSize({ width: 360, height: 800 })
  await page.clock.install()
  await page.goto('/#/sms')
  await expect.poll(() => state.calls.some((call) => call.path === '/api/sms/updates')).toBeTruthy()
  await page.getByPlaceholder('搜索正文').fill('old filter')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  state.failures.add('/api/sms/updates')
  receive(state)
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('SMS Cluster Manager')
  state.failures.delete('/api/sms/updates')
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('(1 条新短信) SMS Cluster Manager')
  await expect(page.getByText('MQTT 已连接')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  await expect(page.locator('.sms-arrival-notification')).toBeInViewport({ ratio: 1 })
  await page.screenshot({ path: test.info().outputPath('sms-alert-mobile.png'), fullPage: true, animations: 'disabled' })
  await page.locator('.sms-arrival-notification').click()
  await expect(page.getByPlaceholder('搜索正文')).toHaveValue('')
  await expect(page).toHaveTitle('SMS Cluster Manager')
  expect(state.calls.filter((call) => call.path === '/api/sms').at(-1).query).not.toHaveProperty('content')
})

test('background polling ignores outbound records and repeated checks; logout clears alerts', async ({ page }) => {
  const state = await installApi(page)
  await page.clock.install()
  await page.goto('/#/dashboard')
  await expect.poll(() => state.calls.some((call) => call.path === '/api/sms/updates')).toBeTruthy()
  state.messages.unshift({ ...state.messages[0], id: 100, direction: 'outbound' })
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('SMS Cluster Manager')
  await page.evaluate(() => Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' }))
  receive(state)
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('(1 条新短信) SMS Cluster Manager')
  await pollAlerts(page, state)
  await pollAlerts(page, state)
  await expect(page).toHaveTitle('(1 条新短信) SMS Cluster Manager')
  await expect(page.locator('.sms-arrival-notification')).toHaveCount(0)
  await page.route('**/api/auth/verify', (route) => route.fulfill({ status: 401, json: { detail: 'not authenticated' } }))
  await page.getByRole('button', { name: '退出', exact: true }).click()
  await expect(page).toHaveURL(/#\/login/)
  await expect(page).toHaveTitle('SMS Cluster Manager')
  expect(await page.evaluate(() => sessionStorage.getItem('sms_cluster_alerts'))).toBeNull()
  const calls = state.calls.filter((call) => call.path === '/api/sms/updates').length
  await page.clock.fastForward(15000)
  expect(state.calls.filter((call) => call.path === '/api/sms/updates')).toHaveLength(calls)
})
