import assert from 'node:assert/strict'
import test from 'node:test'
import { statusPresentation, parseCellInfo } from '../src/utils/status.js'
import { formatTime, formatSimSlot } from '../src/utils/format.js'
test('waiting and unknown outcomes are not displayed as success', () => {
  assert.equal(statusPresentation('published').type, 'info')
  assert.equal(statusPresentation('processing').type, 'info')
  assert.deepEqual(statusPresentation('unknown'), { label: '结果不确定', type: 'warning' })
  assert.equal(statusPresentation('failed').type, 'danger')
  assert.equal(statusPresentation('succeeded').type, 'success')
  assert.equal(statusPresentation(null).label, '—')
})
test('timestamps normalize explicit offsets to Shanghai and retain local values', () => {
  assert.equal(formatTime('2026-09-16T00:00:00Z'), '2026-09-16 08:00:00')
  assert.equal(formatTime('2026-09-16T08:00:00+08:00'), '2026-09-16 08:00:00')
  assert.equal(formatTime('2026-09-16T08:00:00'), '2026-09-16 08:00:00')
  assert.equal(formatTime(null), '—')
  assert.equal(formatSimSlot(0), 'SIM 0')
  assert.equal(formatSimSlot(null), '—')
})
test('cell details accept object and array payloads, including zero-valued identifiers', () => {
  assert.deepEqual(parseCellInfo({ raw_json: '{"cell_info":{"pci":0,"mnc":0}}' }), [
    { pci: 0, mnc: 0 },
  ])
  assert.deepEqual(parseCellInfo({ raw_json: { cell_info: [{ cid: 1 }] } }), [{ cid: 1 }])
  assert.deepEqual(parseCellInfo({ raw_json: 'broken' }), [])
  assert.deepEqual(parseCellInfo(null), [])
})
