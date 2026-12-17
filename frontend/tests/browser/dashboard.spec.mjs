import { test, expect } from '@playwright/test'
import { installApi } from './fixtures.mjs'

for (const width of [1440, 1024, 390, 360]) {
  test(`dashboard SMS sender and receiver remain readable at ${width}px`, async ({ page }) => {
    const state = await installApi(page)
    const historicalSender = '+8613900000007'
    const longSender = '+86138' + '0000000000'.repeat(5)
    const longReceiver = '+86139' + '0000000000'.repeat(5)
    state.messages[1].sender = longSender
    state.messages[1].receiver = longReceiver
    state.messages[2].sender = historicalSender
    state.messages[3].sender = null
    state.messages[3].receiver = ''
    delete state.messages[4].sender
    delete state.messages[4].receiver

    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#/dashboard')
    const cards = page.locator('.overview-message')
    await expect(cards).toHaveCount(5)
    const expectedParties = [
      ['10086', '13800000001'],
      [longSender, longReceiver],
      [historicalSender, '10086'],
      ['—', '—'],
      ['—', '—'],
    ]
    for (const [index, [sender, receiver]] of expectedParties.entries()) {
      const card = cards.nth(index)
      await card.scrollIntoViewIfNeeded()
      const senderRow = card.locator('.message-party').filter({ hasText: '发送方' })
      const receiverRow = card.locator('.message-party').filter({ hasText: '接收方' })
      await expect(senderRow.locator('.message-number')).toHaveText(sender)
      await expect(receiverRow.locator('.message-number')).toHaveText(receiver)
      await expect(senderRow).toBeVisible()
      await expect(receiverRow).toBeVisible()
      expect(await card.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBeTruthy()
    }
    for (const number of await cards.nth(1).locator('.message-number').all()) {
      expect(
        await number.evaluate((el) => {
          const range = document.createRange()
          range.selectNodeContents(el)
          const bounds = el.getBoundingClientRect()
          const lines = [...range.getClientRects()]
          return (
            lines.length > (window.innerWidth < 768 ? 1 : 0) &&
            lines.every(
              (line) => line.left >= bounds.left - 1 && line.right <= bounds.right + 1
            )
          )
        })
      ).toBeTruthy()
    }
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    ).toBeTruthy()
    await expect(cards.nth(0).locator('.status-badge')).toHaveText('已收到')
    await expect(cards.nth(2).locator('.status-badge')).toHaveText('已发送')
    await expect(cards.nth(3).locator('.status-badge')).toHaveText('结果不确定')
    await expect(cards.nth(4).locator('.status-badge')).toHaveText('执行失败')
    await expect(cards.nth(2).locator('.record-meta')).toContainText('2026-09-16 15:00:00')
    await expect(cards.nth(2).locator('.record-meta')).toContainText(state.devices[0].alias)
    await cards.nth(2).click()
    const dialog = page.getByRole('dialog')
    await expect(
      dialog.getByRole('button', { name: historicalSender + ' 复制', exact: true })
    ).toBeVisible()
    await expect(dialog.getByRole('button', { name: '10086 复制', exact: true })).toBeVisible()
    await expect(dialog.locator('.message-body')).toHaveText('定时保号短信')
  })
}
