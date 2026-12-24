'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { ensureMediaAccess, PRIVACY_PANES } = require('../src/media')

function fakes(status, { grant = true, choose = 0 } = {}) {
  const calls = { asked: [], opened: [], dialogs: 0 }
  return {
    calls,
    deps: {
      platform: 'darwin', win: null,
      systemPreferences: { getMediaAccessStatus: () => status, askForMediaAccess: async (d) => { calls.asked.push(d); return grant } },
      dialog: { showMessageBox: async () => { calls.dialogs += 1; return { response: choose } } },
      shell: { openExternal: (u) => calls.opened.push(u) },
    },
  }
}

test('asks the system only for the devices the page requested', async () => {
  const f = fakes('not-determined')
  assert.strictEqual(await ensureMediaAccess(['audio'], f.deps), true)
  assert.deepStrictEqual(f.calls.asked, ['microphone'])
})

test('a denied device points to the privacy settings and is refused', async () => {
  const f = fakes('denied')
  assert.strictEqual(await ensureMediaAccess(['video'], f.deps), false)
  assert.deepStrictEqual(f.calls.opened, [PRIVACY_PANES.camera])
  assert.deepStrictEqual(f.calls.asked, [])
})

test('not now opens nothing; other systems are not asked', async () => {
  const f = fakes('denied', { choose: 1 })
  assert.strictEqual(await ensureMediaAccess(['audio', 'video'], f.deps), false)
  assert.deepStrictEqual([f.calls.opened, f.calls.dialogs], [[], 1])
  assert.strictEqual(await ensureMediaAccess(['audio'], { platform: 'win32' }), true)
})
