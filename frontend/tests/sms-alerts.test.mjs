import assert from 'node:assert/strict'
import test from 'node:test'
import { createRenderer } from 'vue'
import { useSmsAlerts } from '../src/composables/useSmsAlerts.js'

const tick = () => new Promise((resolve) => setTimeout(resolve, 0))
function mount(fetcher, saved) {
  const storage = new Map(saved ? [['sms_cluster_alerts', JSON.stringify(saved)]] : [])
  const events = new Map()
  globalThis.window = {
    setTimeout, clearTimeout,
    sessionStorage: {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key),
    },
  }
  globalThis.document = {
    title: 'SMS Cluster Manager', visibilityState: 'visible',
    addEventListener: (name, fn) => events.set(name, fn),
    removeEventListener: (name) => events.delete(name),
  }
  let state
  const notifications = []
  const renderer = createRenderer({
    createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
    insert() {}, remove() {}, setText() {}, setElementText() {}, patchProp() {},
    parentNode: () => null, nextSibling: () => null,
  })
  const app = renderer.createApp({
    setup() {
      state = useSmsAlerts(fetcher, { onNew: (count) => notifications.push(count) })
      return () => null
    },
  })
  app.mount({})
  return { state, notifications, storage, events, unmount: () => app.unmount() }
}

test('history is silent, new arrivals update title once and persist through reload', async (t) => {
  let response = { latest_id: 10, new_count: 0 }
  const cursors = []
  const vm = mount(async (cursor) => { cursors.push(cursor); return response })
  t.after(vm.unmount)
  await tick()
  assert.deepEqual(vm.notifications, [])
  assert.equal(document.title, 'SMS Cluster Manager')
  response = { latest_id: 12, new_count: 2 }
  await vm.state.refresh()
  await vm.state.refresh()
  assert.deepEqual(vm.notifications, [2])
  assert.equal(document.title, '(2 条新短信) SMS Cluster Manager')
  assert.deepEqual(cursors, [null, 10, 10])
  const saved = JSON.parse(vm.storage.get('sms_cluster_alerts'))
  vm.unmount()
  const reloaded = mount(async () => response, saved)
  t.after(reloaded.unmount)
  await tick()
  assert.equal(reloaded.state.unreadCount.value, 2)
  assert.deepEqual(reloaded.notifications, [])
  response = { latest_id: 12, new_count: 0 }
  reloaded.state.acknowledge(12)
  await tick()
  assert.equal(document.title, 'SMS Cluster Manager')
})

test('failure retains cursor and reminders; later arrivals are detected on recovery', async (t) => {
  let fail = true
  const vm = mount(async () => {
    if (fail) throw new Error('offline')
    return { latest_id: 14, new_count: 4 }
  }, { readCursor: 10, seenCursor: 12, unreadCount: 2 })
  t.after(vm.unmount)
  await tick()
  assert.equal(vm.state.unreadCount.value, 2)
  fail = false
  await vm.state.refresh()
  assert.equal(vm.state.unreadCount.value, 4)
  assert.deepEqual(vm.notifications, [4])
})

test('acknowledgement ignores stale requests and preserves arrivals after the viewed cursor', async (t) => {
  const pending = []
  const cursors = []
  const vm = mount((cursor) => {
    cursors.push(cursor)
    return new Promise((resolve) => pending.push(resolve))
  }, { readCursor: 10, seenCursor: 12, unreadCount: 2 })
  t.after(vm.unmount)
  vm.state.acknowledge(12)
  pending.shift()({ latest_id: 13, new_count: 3 })
  await tick()
  assert.equal(vm.state.unreadCount.value, 0)
  const refresh = vm.state.refresh()
  pending.shift()({ latest_id: 13, new_count: 1 })
  await refresh
  assert.deepEqual(cursors, [10, 12])
  assert.equal(vm.state.unreadCount.value, 1)
  vm.state.acknowledge(12)
  assert.equal(vm.state.unreadCount.value, 1)
})

test('concurrent checks share a request and unmount ignores late completion', async () => {
  let resolve, calls = 0
  const vm = mount(() => { calls++; return new Promise((done) => { resolve = done }) })
  const pending = vm.state.refresh()
  assert.equal(calls, 1)
  vm.unmount()
  resolve({ latest_id: 50, new_count: 50 })
  await pending
  assert.equal(document.title, 'SMS Cluster Manager')
  assert.deepEqual(vm.notifications, [])
  assert.equal(vm.events.size, 0)
  assert.equal(vm.storage.size, 0)
  await vm.state.refresh()
  assert.equal(calls, 1)
})
