import assert from 'node:assert/strict'
import test from 'node:test'

import { useAutoRefresh } from '../src/composables/useAutoRefresh.js'

globalThis.window = globalThis

const wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds))

test('auto refresh waits for the previous request and stops cleanly', async () => {
  let active = 0
  let maximumActive = 0
  let calls = 0
  const refresh = useAutoRefresh(async () => {
    active += 1
    calls += 1
    maximumActive = Math.max(maximumActive, active)
    await wait(12)
    active -= 1
  }, 2)

  refresh.startAutoRefresh()
  await wait(55)
  refresh.stopAutoRefresh()
  const stoppedAt = calls
  await wait(25)

  assert.equal(maximumActive, 1)
  assert.ok(stoppedAt >= 2)
  assert.equal(calls, stoppedAt)
})
