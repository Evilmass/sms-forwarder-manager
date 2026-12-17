import assert from 'node:assert/strict'
import test from 'node:test'
import { commandOutcome, createCommandTracker } from '../src/utils/commandStatus.js'

globalThis.window = globalThis
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))

test('reboot acknowledgement does not claim the device has finished restarting', () => {
  const outcome = commandOutcome({ command: 'reboot', status: 'succeeded' })
  assert.equal(outcome.label, '设备已确认重启命令，请等待重新上线')
  assert.equal(outcome.type, 'info')
  assert.equal(outcome.terminal, true)
  assert.equal(commandOutcome({ command: 'reboot', status: 'unknown' }).type, 'warning')
})

test('publishing is pending and execution result is correlated by command id', async () => {
  const messages = []
  let reads = 0
  const tracker = createCommandTracker(async id => {
    reads += 1
    return { command_id: id, status: reads > 1 ? 'succeeded' : 'published' }
  }, row => messages.push(row), { intervalMs: 2 })
  tracker.track({ command_id: 'one', published: true })
  tracker.track({ command_id: 'one', published: true })
  await wait(30)
  assert.deepEqual(messages.map(row => row.status), ['published', 'succeeded'])
  assert.ok(messages.every(row => row.command_id === 'one'))
  tracker.stop()
})

test('missing receipt becomes unknown without executing another command', async () => {
  const messages = []
  const tracker = createCommandTracker(async id => ({ command_id: id, status: 'published' }),
    row => messages.push(row), { intervalMs: 2, timeoutMs: 8 })
  tracker.track({ command_id: 'timeout', published: true })
  await wait(40)
  assert.equal(messages.at(-1).status, 'unknown')
  tracker.stop()
})

test('stopping suppresses in-flight completion feedback and legacy failures are supported', async () => {
  const messages = []
  let complete
  const tracker = createCommandTracker(() => new Promise(resolve => { complete = resolve }), row => messages.push(row))
  tracker.track({ command_id: 'unmounted', published: true })
  tracker.stop()
  complete({ command_id: 'unmounted', status: 'failed' })
  await wait(10)
  assert.equal(messages.length, 1)
  assert.equal(commandOutcome({ published: false }).status, 'publish_failed')
})
