import assert from 'node:assert/strict'
import test from 'node:test'
import { createRenderer } from 'vue'
import { usePageData } from '../src/composables/usePageData.js'
globalThis.window = globalThis
const tick = () => new Promise((resolve) => setTimeout(resolve, 0))
function mount(fetcher, options = {}) {
  let state,
    registration,
    released = 0
  const received = []
  const renderer = createRenderer({
    createElement: () => ({}),
    createText: () => ({}),
    createComment: () => ({}),
    insert() {},
    remove() {},
    setText() {},
    setElementText() {},
    patchProp() {},
    parentNode: () => null,
    nextSibling: () => null,
  })
  const app = renderer.createApp({
    setup() {
      state = usePageData(fetcher, {
        autoRefresh: false,
        onData: (data) => received.push(data),
        ...options,
      })
      return () => null
    },
  })
  app.provide('registerPageRefresh', (value) => {
    registration = value
    return () => released++
  })
  app.mount({})
  return {
    state,
    received,
    unmount: () => app.unmount(),
    get registration() {
      return registration
    },
    get released() {
      return released
    },
  }
}

test('header registration reloads silently and retains data on failure', async () => {
  let fail = false,
    finish
  const vm = mount(
    () =>
      new Promise((resolve, reject) => {
        finish = () => (fail ? reject(new Error('offline')) : resolve(['kept']))
      })
  )
  assert.equal(vm.state.loading.value, true)
  finish()
  await tick()
  assert.equal(vm.state.loading.value, false)
  assert.deepEqual(vm.received, [['kept']])
  fail = true
  const pending = vm.registration.load()
  assert.equal(vm.state.loading.value, false)
  assert.equal(vm.state.refreshing.value, true)
  finish()
  await pending
  assert.equal(vm.state.error.value, 'offline')
  assert.deepEqual(vm.received, [['kept']])
  fail = false
  const retry = vm.registration.load()
  finish()
  await retry
  assert.equal(vm.state.error.value, '')
  vm.unmount()
  assert.equal(vm.released, 1)
})

test('newest request wins and unmount rejects in-flight completion', async () => {
  const resolvers = []
  const vm = mount(() => new Promise((resolve) => resolvers.push(resolve)))
  const newer = vm.state.load()
  resolvers[1]('new')
  await newer
  resolvers[0]('old')
  await tick()
  assert.deepEqual(vm.received, ['new'])
  const last = vm.state.load()
  vm.unmount()
  resolvers[2]('after-unmount')
  await last
  assert.deepEqual(vm.received, ['new'])
  await vm.state.load()
  assert.equal(resolvers.length, 3)
})

test('editing pauses scheduled refresh; manual refresh remains available', async () => {
  let editing = true,
    calls = 0
  const vm = mount(async () => ++calls, { autoRefresh: true, intervalMs: 8, paused: () => editing })
  await new Promise((resolve) => setTimeout(resolve, 20))
  assert.equal(calls, 0)
  await vm.registration.load()
  assert.equal(calls, 1)
  editing = false
  await new Promise((resolve) => setTimeout(resolve, 20))
  assert.ok(calls > 1)
  vm.unmount()
  const ended = calls
  await new Promise((resolve) => setTimeout(resolve, 20))
  assert.equal(calls, ended)
})
