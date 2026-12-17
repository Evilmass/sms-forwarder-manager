import { test, expect } from '@playwright/test'
import { installApi } from './fixtures.mjs'

async function openSchedule(page, mobile = false, index = 0) {
  await page.goto('/#/devices')
  if (mobile) await page.locator('.mobile-records').getByRole('button', { name: '定时重启', exact: true }).nth(index).click()
  else {
    await page.locator('.desktop-table').getByRole('button', { name: '更多', exact: true }).nth(index).click()
    await page.getByRole('menuitem', { name: '定时重启', exact: true }).click()
  }
  const dialog = page.getByRole('dialog', { name: '定时重启', exact: true })
  await expect(dialog.getByRole('button', { name: '保存计划' })).toBeEnabled()
  return dialog
}

for (const width of [1440, 360]) {
  test(`configure and disable reboot schedule at ${width}px, waiting for receipt`, async ({ page }) => {
    const state = await installApi(page)
    await page.setViewportSize({ width, height: 900 })
    const dialog = await openSchedule(page, width < 768)
    await dialog.locator('.el-switch').click()
    await dialog.getByLabel('重启时间', { exact: true }).fill('04:30')
    for (const day of ['周二', '周四', '周六', '周日']) await dialog.getByText(day, { exact: true }).click()
    await dialog.getByRole('button', { name: '保存计划' }).click()
    const path = `/api/devices/${state.devices[0].device_id}/reboot-schedule`
    await expect.poll(() => state.calls.find(call => call.method === 'PUT' && call.path === path)?.body)
      .toEqual({ enabled: true, time: '04:30', weekdays: [1, 3, 5], version: 0 })
    await expect(dialog.getByText('已保存，等待设备确认', { exact: true })).toBeVisible()
    await expect(dialog.getByText('设备已确认，计划已生效', { exact: true })).toBeHidden()
    const schedule = state.rebootSchedules[state.devices[0].device_id]
    Object.assign(schedule, { sync_pending: false, sync_state: 'synced', ack_version: 1 })
    await expect(dialog.getByText('设备已确认，计划已生效', { exact: true })).toBeVisible({ timeout: 8000 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1)
    await page.screenshot({ path: `../docs/screenshots/ui/${width}/reboot-schedule.png`, fullPage: false })
    await dialog.locator('.el-switch').click()
    await dialog.getByRole('button', { name: '保存计划' }).click()
    await expect.poll(() => schedule.enabled).toBe(false)
    await expect(dialog.getByText('设备已确认，定时重启已关闭', { exact: true })).toBeHidden()
    Object.assign(schedule, { sync_pending: false, sync_state: 'synced', ack_version: 2 })
    await expect(dialog.getByText('设备已确认，定时重启已关闭', { exact: true })).toBeVisible({ timeout: 8000 })
    expect(state.calls.some(call => call.body?.command === 'reboot')).toBeFalsy()
  })
}

test('polling preserves edits; empty weekdays and save failure keep the dialog usable', async ({ page }) => {
  const state = await installApi(page)
  const dialog = await openSchedule(page)
  const path = `/api/devices/${state.devices[0].device_id}/reboot-schedule`
  await dialog.getByLabel('重启时间', { exact: true }).fill('05:25')
  const reads = () => state.calls.filter(call => call.path === path && call.method === 'GET').length
  await expect.poll(reads, { timeout: 8000 }).toBeGreaterThan(1)
  await expect(dialog.getByLabel('重启时间', { exact: true })).toHaveValue('05:25')
  for (const day of ['周一', '周二', '周三', '周四', '周五', '周六', '周日']) await dialog.getByText(day, { exact: true }).click()
  await expect(dialog.getByRole('button', { name: '保存计划' })).toBeDisabled()
  await dialog.getByRole('button', { name: '每天', exact: true }).click()
  state.failures.add(path)
  await dialog.getByRole('button', { name: '保存计划' }).click()
  await expect(dialog.getByText('测试网络故障', { exact: true })).toBeVisible()
  await expect(dialog.getByLabel('重启时间', { exact: true })).toHaveValue('05:25')
  state.failures.delete(path)
  await dialog.getByRole('button', { name: '保存计划' }).click()
  await expect(dialog.getByText('已保存，等待设备确认', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()
  const count = reads()
  await page.clock.install()
  await page.clock.fastForward(16000)
  expect(reads()).toBe(count)
})

test('offline old firmware can save a plan without claiming activation', async ({ page }) => {
  const state = await installApi(page)
  await page.setViewportSize({ width: 360, height: 900 })
  const dialog = await openSchedule(page, true, 2)
  await dialog.locator('.el-switch').click()
  await dialog.getByRole('button', { name: '保存计划' }).click()
  await expect(dialog.getByText('等待设备升级', { exact: true })).toBeVisible()
  await expect(dialog.getByText(/设备离线，将在上线后同步/)).toBeVisible()
  expect(state.calls.some(call => call.path.endsWith('/commands'))).toBeFalsy()
})
