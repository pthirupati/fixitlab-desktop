'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { recoveryDialog, confirmReset } = require('../src/recovery')
const { RECOVERY_RE } = require('../src/backend')

test('a damaged database offers the last copy first and quitting on Escape', () => {
  const { options, choices } = recoveryDialog({ reason: 'damaged', copies: [{ name: 'before-2.0.0.sqlite3', created: '2026-01-02T00:00:00Z' }] })
  assert.strictEqual(choices[0], 'restore:before-2.0.0.sqlite3')
  assert.ok(choices.includes('ignore') && choices.includes('reset'))
  assert.strictEqual(choices[options.cancelId], null)
  assert.strictEqual(options.buttons.length, choices.length)
})

test('without a copy there is nothing to restore, and starting fresh is asked twice', () => {
  const { choices } = recoveryDialog({ reason: 'failed', copies: [] })
  assert.ok(!choices.some((c) => c && c.startsWith('restore:')))
  assert.ok(choices.includes('retry'))
  assert.strictEqual(confirmReset().defaultId, 0)
})

test('the engine line is recognised', () => {
  const match = RECOVERY_RE.exec('log\nFIXITLAB_RECOVERY {"reason":"damaged","copies":[]}\n')
  assert.strictEqual(JSON.parse(match[1]).reason, 'damaged')
})
