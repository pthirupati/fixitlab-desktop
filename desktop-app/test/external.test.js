const test = require('node:test')
const assert = require('node:assert')
const { openExternal, isKnownPage } = require('../src/external')
const { isPermissionAllowed } = require('../src/security')

const fake = (response) => {
  const opened = []
  const asked = []
  return {
    opened, asked,
    shell: { openExternal: async (u) => opened.push(u) },
    dialog: { showMessageBox: async (o) => { asked.push(o); return { response } } },
  }
}

test('an unknown host is not opened without confirmation', async () => {
  const no = fake(0)
  assert.equal(await openExternal('https://evil.example/?d=secret', no), false)
  assert.deepEqual(no.opened, [])
  assert.equal(no.asked[0].detail, 'https://evil.example/?d=secret')
  const yes = fake(1)
  assert.equal(await openExternal('https://evil.example/x', yes), true)
  assert.deepEqual(yes.opened, ['https://evil.example/x'])
})

test('the project pages open without a question, lookalikes do not', async () => {
  const f = fake(0)
  assert.equal(await openExternal('https://github.com/pthirupati/fixitlab-desktop/releases', f), true)
  assert.equal(f.asked.length, 0)
  for (const url of ['https://github.com/someone/else', 'https://github.com/pthirupati/fixitlab-desktop-evil',
    'https://github.com/pthirupati/fixitlab-desktop/../../x', 'https://fixitlab-desktop.vercel.app.evil.example/',
    'https://user@ollama.com/download', 'http://github.com/pthirupati/fixitlab-desktop']) {
    assert.equal(isKnownPage(url), false, url)
  }
})

test('a script cannot pile up questions', async () => {
  let release
  const dialog = { showMessageBox: () => new Promise((r) => { release = r }) }
  const shell = { openExternal: async () => {} }
  const first = openExternal('https://a.example/', { shell, dialog })
  assert.equal(await openExternal('https://b.example/', { shell, dialog }), false)
  release({ response: 0 })
  assert.equal(await first, false)
})

test('camera and microphone only on interview pages; no clipboard reading', () => {
  const at = (path) => `http://127.0.0.1:8801${path}`
  assert.ok(isPermissionAllowed('media', at('/interviews/room/1'), 8801))
  assert.equal(isPermissionAllowed('media', at('/lab/1'), 8801), false)
  assert.equal(isPermissionAllowed('media', at('/interviews-x'), 8801), false)
  assert.equal(isPermissionAllowed('media', at('/interviews/room/1'), 8801, at('/lab/1')), false)
  assert.equal(isPermissionAllowed('clipboard-read', at('/lab/1'), 8801), false)
  assert.ok(isPermissionAllowed('clipboard-sanitized-write', at('/lab/1'), 8801))
})
