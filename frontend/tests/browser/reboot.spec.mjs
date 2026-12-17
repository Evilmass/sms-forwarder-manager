import { test, expect } from '@playwright/test'
import { installApi } from './fixtures.mjs'

const rebootPosts = (state) => state.calls.filter((call) => call.method === 'POST' && call.body?.command === 'reboot')

async function openDeviceReboot(page, mobile) {
  if (mobile) {
    await page.locator('.mobile-records').getByRole('button', { name: '重启设备', exact: true }).nth(1).click()
  } else {
    await page.locator('.desktop-table').getByRole('button', { name: '更多', exact: true }).nth(1).click()
    await page.getByRole('menuitem', { name: '重启设备', exact: true }).click()
  }
}

async function openCommandReboot(page) {
  await page.locator('.command-toolbar').getByRole('button', { name: '更多操作' }).click()
  await page.getByRole('menuitem', { name: '重启设备', exact: true }).click()
}

for (const width of [1440, 360]) {
  test(`single-device reboot at ${width}px confirms target and tracks acknowledgement`, async ({ page }) => {
    const state = await installApi(page)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#/devices')
    await openDeviceReboot(page, width < 1024)
    const dialog = page.getByRole('dialog', { name: '重启设备', exact: true })
    await expect(dialog).toContainText(state.devices[1].device_id)
    expect(await dialog.locator('.el-message-box').evaluate((el) => el.getBoundingClientRect().width)).toBeLessThanOrEqual(Math.min(420, width - 32))
    expect(rebootPosts(state)).toHaveLength(0)
    await dialog.getByRole('button', { name: '取消', exact: true }).click()
    await expect(dialog).toBeHidden()
    expect(rebootPosts(state)).toHaveLength(0)

    await openDeviceReboot(page, width < 1024)
    await expect(dialog).toBeVisible()
    await page.screenshot({ path: `../docs/screenshots/ui/${width}/device-reboot.png`, animations: 'disabled' })
    await dialog.getByRole('button', { name: '重启', exact: true }).click()
    await expect.poll(() => rebootPosts(state).length).toBe(1)
    expect(rebootPosts(state)[0]).toMatchObject({
      path: `/api/devices/${state.devices[1].device_id}/commands`,
      body: { command: 'reboot', args: {} },
    })
    await expect(page.getByText(/已下发，等待设备回执 \(tracked-browser-command\)/)).toBeVisible()
    state.commandStatus = 'succeeded'
    await expect(page.getByText(/设备已确认重启命令，请等待重新上线 \(tracked-browser-command\)/)).toBeVisible({ timeout: 8000 })
    expect(rebootPosts(state)).toHaveLength(1)
  })

  test(`command-center reboot at ${width}px cancels safely and never retries unknown results`, async ({ page }) => {
    const state = await installApi(page)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#/commands')
    await expect(page.locator('.update-note')).toBeVisible()
    await page.locator('.command-toolbar .el-select').click()
    const device = state.devices[1]
    await page.getByRole('option', { name: `${device.alias} (${device.device_id})`, exact: true }).click()
    await openCommandReboot(page)
    const dialog = page.getByRole('dialog', { name: '重启设备', exact: true })
    await expect(dialog).toContainText(device.device_id)
    expect(await dialog.locator('.el-message-box').evaluate((el) => el.getBoundingClientRect().width)).toBeLessThanOrEqual(Math.min(420, width - 32))
    await dialog.getByRole('button', { name: '取消', exact: true }).click()
    await expect(dialog).toBeHidden()
    expect(rebootPosts(state)).toHaveLength(0)

    await openCommandReboot(page)
    await expect(dialog).toBeVisible()
    await page.screenshot({ path: `../docs/screenshots/ui/${width}/command-reboot.png`, animations: 'disabled' })
    await dialog.getByRole('button', { name: '重启', exact: true }).click()
    await expect.poll(() => rebootPosts(state).length).toBe(1)
    expect(rebootPosts(state)[0]).toMatchObject({ path: `/api/devices/${device.device_id}/commands`, body: { command: 'reboot', args: {} } })
    state.commandStatus = 'unknown'
    await expect(page.getByText(/结果不确定 \(tracked-browser-command\)/)).toBeVisible({ timeout: 8000 })
    await page.clock.install()
    await page.clock.fastForward(130000)
    expect(rebootPosts(state)).toHaveLength(1)
  })
}

test('reboot selected inside command dialog still requires confirmation', async ({ page }) => {
  const state = await installApi(page)
  await page.goto('/#/commands')
  await expect(page.locator('.update-note')).toBeVisible()
  await page.getByRole('button', { name: '发送短信', exact: true }).first().click()
  const editor = page.getByRole('dialog', { name: '执行命令', exact: true })
  await editor.locator('.el-select').nth(1).click()
  await page.getByRole('option', { name: '重启设备', exact: true }).click()
  await editor.getByRole('button', { name: '执行', exact: true }).click()
  const confirm = page.getByRole('dialog', { name: '重启设备', exact: true })
  await confirm.getByRole('button', { name: '取消', exact: true }).click()
  await expect(confirm).toBeHidden()
  await expect(editor).toBeVisible()
  expect(rebootPosts(state)).toHaveLength(0)
  await editor.getByRole('button', { name: '执行', exact: true }).click()
  await confirm.getByRole('button', { name: '重启', exact: true }).click()
  await expect.poll(() => rebootPosts(state).length).toBe(1)
  expect(rebootPosts(state)[0].body).toEqual({ command: 'reboot', args: {} })
  await expect(editor).toBeHidden()
})

for (const route of ['devices', 'commands']) {
  test(`${route} reboot reports publish failure without tracking or retrying`, async ({ page }) => {
    const state = await installApi(page)
    let posts = 0
    await page.route('**/api/devices/*/commands', async (request) => {
      posts += 1
      await request.fulfill({ json: { command_id: 'failed-reboot', published: false, publish_error: 'MQTT 未连接' } })
    })
    await page.goto('/#/' + route)
    await expect(page.locator('.update-note')).toBeVisible()
    if (route === 'devices') await openDeviceReboot(page, false)
    else await openCommandReboot(page)
    await page.getByRole('dialog', { name: '重启设备', exact: true }).getByRole('button', { name: '重启', exact: true }).click()
    await expect(page.getByText('发送失败: MQTT 未连接', { exact: true })).toBeVisible()
    await page.clock.install()
    await page.clock.fastForward(130000)
    expect(posts).toBe(1)
    expect(state.calls.some((call) => call.path === '/api/commands/failed-reboot')).toBe(false)
  })
}
