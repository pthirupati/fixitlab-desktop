'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { ensureMediaAccess, PRIVACY_PANES, BUNDLE_ID } = require('../src/media')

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
  const f = fakes('denied', { choose: 2 })
  assert.strictEqual(await ensureMediaAccess(['audio', 'video'], f.deps), false)
  assert.deepStrictEqual([f.calls.opened, f.calls.dialogs], [[], 1])
  assert.strictEqual(await ensureMediaAccess(['audio'], { platform: 'win32' }), true)
})

test('"Ask me again" forgets the stale answer for this app and asks the system again', async () => {
  const f = fakes('denied', { choose: 1 })
  const reset = []
  f.deps.reset = async (d) => { reset.push(d); return true }
  assert.strictEqual(await ensureMediaAccess(['audio'], f.deps), true)
  assert.deepStrictEqual([reset, f.calls.asked, f.calls.opened], [['microphone'], ['microphone'], []])
})

test('when asking again is still refused, the learner is told to reopen the app', async () => {
  const f = fakes('denied', { choose: 1, grant: false })
  f.deps.reset = async () => true
  assert.strictEqual(await ensureMediaAccess(['video'], f.deps), false)
  assert.strictEqual(f.calls.dialogs, 2)
})

test('a restricted device is explained and nothing is reset', async () => {
  const f = fakes('restricted')
  f.deps.reset = async () => { throw new Error('must not reset') }
  assert.strictEqual(await ensureMediaAccess(['video'], f.deps), false)
  assert.deepStrictEqual(f.calls.opened, [])
})

test('the reset is limited to the bundle the app is built as', () => {
  assert.strictEqual(BUNDLE_ID, require('../package.json').build.appId)
})
