import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { installApi } from './fixtures.mjs'
const pages = [
  ['dashboard', '仪表盘'],
  ['devices', '设备管理'],
  ['sim-cards', 'SIM 档案'],
  ['sms', '短信记录'],
  ['scheduled-sms', '定时短信'],
  ['notifications', '通知渠道'],
  ['commands', '命令中心'],
  ['login', '登录工作台'],
]
for (const width of [1440, 1024, 390, 360]) {
  test(`all pages at ${width}px: readable, no overflow or component errors`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (
        (message.type() === 'error' && !message.text().includes('401 (Unauthorized)')) ||
        /Failed to resolve|not defined on instance/.test(message.text())
      )
        errors.push(message.text())
    })
    await page.setViewportSize({ width, height: 900 })
    await installApi(page)
    const directory = new URL(`../../../docs/screenshots/ui/${width}/`, import.meta.url)
    await mkdir(directory, { recursive: true })
    for (const [route, title] of pages) {
      if (route === 'login') {
        await page.unrouteAll({ behavior: 'wait' })
        await installApi(page, { loggedIn: false })
        await page.evaluate(() => localStorage.removeItem('sms_cluster_token'))
      }
      await page.goto('/#/' + route)
      await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
      if (route !== 'login') {
        await expect(page.locator('.update-note')).toBeVisible()
        await expect(page.getByText('MQTT 已连接', { exact: true })).toBeVisible()
      }
      await page.evaluate(() => document.fonts.ready)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
        .toBeLessThanOrEqual(1)
      if (width >= 768)
        for (const table of await page.locator('.desktop-table .el-scrollbar__wrap').all()) {
          expect(await table.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBeTruthy()
        }
      await page.screenshot({
        path: new URL(route + '.png', directory).pathname.replace(/^\/(\w:)/, '$1'),
        fullPage: true,
        animations: 'disabled',
      })
    }
    expect(errors).toEqual([])
  })
}

test('device details retain advanced fields; selection and edit survive refresh', async ({
  page,
}) => {
  const state = await installApi(page)
  await page.goto('/#/devices')
  await expect(page.locator('.update-note')).toBeVisible()
  await expect(page.locator('.batch-toolbar')).toBeHidden()
  await page.locator('.desktop-table tbody tr').first().locator('.el-checkbox').click()
  await expect(page.locator('.batch-toolbar')).toContainText('已选 1 台')
  await page.getByRole('button', { name: '刷新当前页面' }).click()
  await expect(page.locator('.batch-toolbar')).toContainText('已选 1 台')
  await page.getByRole('button', { name: '编辑 test-air8000-01 的别名', exact: true }).click()
  await page.getByRole('textbox', { name: '设备别名' }).first().fill('编辑中的别名')
  await page.getByRole('button', { name: '刷新当前页面' }).click()
  await expect(page.getByRole('textbox', { name: '设备别名' }).first()).toHaveValue('编辑中的别名')
  await page.getByRole('button', { name: '保存', exact: true }).first().click()
  await expect.poll(() => state.devices[0].alias).toBe('编辑中的别名')
  await page.locator('.desktop-table tbody .text-button').first().click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByText('公网 IP', { exact: true })).toBeVisible()
  await expect(drawer.getByText('198.51.100.10', { exact: true })).toBeVisible()
  await expect(drawer.getByText('ICCID', { exact: true })).toBeVisible()
  await expect(drawer.getByText('基站信息', { exact: true })).toBeVisible()
})

test('SMS full text, semantic status, and export use applied filters', async ({ page }) => {
  const state = await installApi(page)
  state.messages[0].content = '长短信内容\n' + '用于检查长文本和换行。'.repeat(100)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/sms')
  await expect(page.locator('.update-note')).toBeVisible()
  await expect(page.locator('.mobile-records').getByText('执行失败', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看全文', exact: true }).first().click()
  await expect(page.locator('.message-body')).toHaveText(state.messages[0].content)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  await page.locator('.el-drawer__close-btn').click()
  await page.getByPlaceholder('搜索正文').fill('已查询条件')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  await expect
    .poll(() => state.calls.filter((c) => c.path === '/api/sms').at(-1).query.content)
    .toBe('已查询条件')
  await page.getByPlaceholder('搜索正文').fill('尚未提交')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 CSV' }).click()
  await download
  const exported = state.calls.find((c) => c.path === '/api/data/export/sms')
  // Clicking export commits the focused input through its existing change event.
  const lastQuery = state.calls.filter((c) => c.path === '/api/sms').at(-1)
  expect(exported.query).toEqual(
    Object.fromEntries(
      Object.entries(lastQuery.query).filter(([key]) => !['page', 'page_size'].includes(key))
    )
  )
})

test('all pages respond to header refresh and preserve old data on failure', async ({ page }) => {
  const state = await installApi(page)
  const endpoints = [
    '/api/dashboard/summary',
    '/api/devices',
    '/api/sim-cards',
    '/api/sms',
    '/api/scheduled-sms',
    '/api/notifications',
    '/api/commands',
  ]
  for (let i = 0; i < endpoints.length; i++) {
    await page.goto('/#/' + pages[i][0])
    await expect(page.locator('.update-note')).toBeVisible()
    const before = state.calls.filter((c) => c.path === endpoints[i]).length
    await page.getByRole('button', { name: '刷新当前页面' }).click()
    await expect
      .poll(() => state.calls.filter((c) => c.path === endpoints[i]).length)
      .toBeGreaterThan(before)
  }
  state.failures.add('/api/commands')
  await page.getByRole('button', { name: '刷新当前页面' }).click()
  await expect(page.getByRole('alert')).toContainText('刷新失败')
  await expect(page.locator('.desktop-table')).toContainText('发送短信')
  state.failures.clear()
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.locator('.refresh-error')).toBeHidden()
})

test('notification editor preserves masked secrets; command receipt never republishes', async ({
  page,
}) => {
  const state = await installApi(page)
  await page.goto('/#/notifications')
  await page
    .locator('.desktop-table')
    .getByRole('button', { name: '编辑', exact: true })
    .first()
    .click()
  await expect(page.locator('input[type=password]').first()).toHaveValue('')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect.poll(() => state.calls.filter((c) => c.method === 'PATCH').length).toBe(1)
  expect(state.calls.find((c) => c.method === 'PATCH').body.config.url).toBeUndefined()
  await page.goto('/#/commands')
  await page.getByRole('button', { name: '发送短信', exact: true }).first().click()
  await page.getByRole('dialog').getByPlaceholder('+8613800000000').fill('13800000009')
  await page.getByRole('dialog').getByPlaceholder('短信内容').fill('浏览器测试')
  await page.getByRole('button', { name: '执行', exact: true }).click()
  await expect
    .poll(
      () => state.calls.filter((c) => c.method === 'POST' && c.path.endsWith('/commands')).length
    )
    .toBe(1)
  state.commandStatus = 'unknown'
  await expect(page.getByText(/结果不确定 \(tracked-browser-command\)/)).toBeVisible({
    timeout: 8000,
  })
  expect(
    state.calls.filter((c) => c.method === 'POST' && c.path.endsWith('/commands'))
  ).toHaveLength(1)
})

test('scheduled tasks retain both execution modes, pending sync and manual execution', async ({
  page,
}) => {
  const state = await installApi(page)
  await page.goto('/#/scheduled-sms')
  await expect(page.locator('.desktop-table')).toContainText('待同步')
  await expect(
    page.locator('.desktop-table .status-badge').filter({ hasText: '已下发，等待回执' })
  ).toHaveClass(/el-tag--info/)
  await page
    .locator('.desktop-table')
    .getByRole('button', { name: '编辑', exact: true })
    .first()
    .click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('管理端', { exact: true })).toBeVisible()
  await expect(dialog.getByText('设备端', { exact: true })).toBeVisible()
  await page.clock.install()
  const beforeRefresh = state.calls.filter(
    (c) => c.path === '/api/scheduled-sms' && c.method === 'GET'
  ).length
  await page.clock.fastForward(11000)
  expect(
    state.calls.filter((c) => c.path === '/api/scheduled-sms' && c.method === 'GET')
  ).toHaveLength(beforeRefresh)
  await expect(dialog.locator('textarea')).toHaveValue('定时保号短信')
  await dialog.locator('textarea').fill('更新后的保号短信')
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await expect.poll(() => state.calls.some((c) => c.path === '/api/scheduled-sms/1' && c.method === 'PATCH')).toBeTruthy()
  const update = state.calls.find((c) => c.path === '/api/scheduled-sms/1' && c.method === 'PATCH')
  expect(update.body).toEqual({ content: '更新后的保号短信' })
  await page
    .locator('.desktop-table tbody')
    .getByRole('button', { name: '更多', exact: true })
    .first()
    .click()
  await page.getByRole('menuitem', { name: '立即发送', exact: true }).click()
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect.poll(() => state.calls.filter((c) => c.path.endsWith('/run-now')).length).toBe(1)
})

test('batch controls address selected devices and keep all maintenance options', async ({
  page,
}) => {
  const state = await installApi(page)
  await page.goto('/#/devices')
  await page.locator('.desktop-table tbody tr').first().locator('.el-checkbox').click()
  await page.locator('.desktop-table tbody tr').nth(1).locator('.el-checkbox').click()
  await page.locator('.batch-toolbar').getByRole('button', { name: '更多操作' }).click()
  for (const text of ['设备信息', '轮询间隔', '切换 SIM', '重启设备'])
    await expect(page.getByRole('menuitem', { name: text, exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.locator('.batch-toolbar').getByRole('button', { name: '发送短信' }).click()
  await page.getByPlaceholder('接收短信的手机号码').fill('13800000009')
  await page.getByRole('dialog').getByPlaceholder('短信内容').fill('批量浏览器测试')
  await page.getByRole('button', { name: '执行', exact: true }).click()
  await expect
    .poll(() => state.calls.filter((c) => c.path === '/api/commands/batch').length)
    .toBe(1)
  const command = state.calls.find((c) => c.path === '/api/commands/batch')
  expect(command.body.device_ids).toEqual(state.devices.slice(0, 2).map((d) => d.device_id))
  expect(command.body.command).toBe('send_sms')
  expect(command.body.args.content).toBe('批量浏览器测试')
})

test('long names and all editor dialogs fit a 360px viewport', async ({ page }) => {
  const state = await installApi(page)
  state.devices[0].alias = '很长的设备别名用于验证手机完整显示'.repeat(6)
  state.devices[0].raw_json = '{invalid'
  await page.setViewportSize({ width: 360, height: 800 })
  for (const [route, button] of [
    ['devices', null],
    ['notifications', '添加渠道'],
    ['scheduled-sms', '新建任务'],
    ['commands', '发送短信'],
  ]) {
    await page.goto('/#/' + route)
    await expect(page.locator('.update-note')).toBeVisible()
    if (button) {
      await page.getByRole('button', { name: button, exact: true }).first().click()
      await expect(page.getByRole('dialog')).toBeVisible()
      expect(
        await page
          .getByRole('dialog')
          .evaluate(
            (el) =>
              el.getBoundingClientRect().right <= window.innerWidth &&
              el.getBoundingClientRect().left >= 0
          )
      ).toBeTruthy()
      if (route === 'notifications') {
        await expect(page.locator('input[type=password]').first()).toHaveValue('')
        await expect(page.getByText('.env 已配置', { exact: true }).first()).toBeVisible()
      }
    }
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)
    ).toBeTruthy()
  }
  await page.goto('/#/sms')
  await page.getByRole('button', { name: '更多筛选' }).click()
  await page.getByPlaceholder('开始', { exact: true }).click()
  await expect(page.locator('.el-date-range-picker:visible')).toBeVisible()
  expect(
    await page
      .locator('.el-date-range-picker:visible')
      .evaluate((el) => el.getBoundingClientRect().width <= innerWidth)
  ).toBeTruthy()
})

test('login rate-limit countdown stops when the login page unmounts', async ({ page }) => {
  await installApi(page, { loggedIn: false })
  await page.addInitScript(() => {
    const originalSet = window.setInterval,
      originalClear = window.clearInterval
    window.loginIntervals = new Set()
    window.setInterval = (callback, interval, ...args) => {
      const id = originalSet(callback, interval, ...args)
      if (interval === 1000) window.loginIntervals.add(id)
      return id
    }
    window.clearInterval = (id) => {
      window.loginIntervals.delete(id)
      return originalClear(id)
    }
  })
  await page.goto('/#/login')
  await page.getByRole('textbox', { name: '用户名', exact: true }).fill('browser-test')
  await page.getByRole('textbox', { name: '密码', exact: true }).fill('not-a-real-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('尝试次数过多')
  expect(await page.evaluate(() => window.loginIntervals.size)).toBe(1)
  await page.evaluate(() => {
    localStorage.setItem('sms_cluster_token', 'browser-test-session')
    location.hash = '#/sms'
  })
  await expect(page.getByRole('heading', { name: '短信记录' })).toBeVisible()
  expect(await page.evaluate(() => window.loginIntervals.size)).toBe(0)
})

test('mobile navigation, empty states, offline health and missing fields', async ({ page }) => {
  await installApi(page, { empty: true, offline: true })
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/#/dashboard')
  await expect(page.getByText('暂无设备数据')).toBeVisible()
  await expect(page.getByText('MQTT 离线', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '打开导航' }).click()
  await page.getByRole('navigation').getByRole('link', { name: '短信记录' }).click()
  await expect(page.getByRole('heading', { name: '短信记录' })).toBeVisible()
  await expect(page.locator('.mobile-records').getByText('暂无短信记录')).toBeVisible()
  await expect(page.locator('.mobile-overlay')).toBeHidden()
})
