'use strict'
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const http = require('node:http')
const { restoreBounds, minSize, load, save, MIN } = require('../src/windowState')
const { createLog } = require('../src/shellLog')
const { Backend } = require('../src/backend')

const screen = [{ x: 0, y: 25, width: 1440, height: 875 }]
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'fxl-shell-'))

test('the window reopens where it was left', () => {
  assert.deepEqual(restoreBounds({ x: 40, y: 60, width: 1200, height: 700, maximized: true }, screen),
    { x: 40, y: 60, width: 1200, height: 700, maximized: true, fullscreen: false })
})

test('a window from a screen that is gone, or a damaged file, still opens on screen', () => {
  assert.equal(restoreBounds({ x: 3000, y: 60, width: 1200, height: 700 }, screen).x, undefined)
  for (const bad of [null, 'x', { width: 'wide', height: -4 }]) {
    const b = restoreBounds(bad, screen)
    assert.ok(b.width >= MIN.width && b.height >= MIN.height)
  }
})

// 1366x768 at 150% and 1920x1080 at 175%, less a taskbar.
for (const area of [{ x: 0, y: 0, width: 910, height: 512 }, { x: 0, y: 0, width: 1097, height: 577 }]) {
  test(`the whole window fits a ${area.width}x${area.height} work area`, () => {
    for (const saved of [null, { x: 200, y: 100, width: 1360, height: 860 }]) {
      const b = restoreBounds(saved, [area])
      assert.ok(b.width <= area.width && b.height <= area.height)
      if (b.x !== undefined) assert.ok(b.x >= area.x && b.x + b.width <= area.x + area.width && b.y + b.height <= area.y + area.height)
    }
    const min = minSize(area)
    assert.ok(min.width <= area.width && min.height <= area.height)
  })
}

test('the minimum size is unchanged on a screen that can hold it', () => {
  assert.deepEqual(minSize(screen[0]), MIN)
  assert.deepEqual(minSize(undefined), MIN)
})

test('the size is written and read back', () => {
  const file = path.join(tmp(), 'window-state.json')
  save(file, { getNormalBounds: () => ({ x: 1, y: 30, width: 1000, height: 650 }), isMaximized: () => false, isFullScreen: () => false })
  assert.equal(load(file).width, 1000)
})

test('the shell log keeps one record per line', () => {
  const dir = tmp()
  createLog(dir)('ERROR', 'boom\n  at somewhere')
  const lines = fs.readFileSync(path.join(dir, 'logs', 'shell.log'), 'utf8').trim().split('\n')
  assert.equal(lines.length, 1)
  assert.match(lines[0], /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} ERROR boom \| {3}at somewhere$/)
})

test('quitting asks the engine to clean up, with the launch token', async () => {
  const seen = []
  const server = http.createServer((req, res) => { seen.push([req.method, req.url, req.headers['x-fixitlab-token']]); res.end('{}') })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  const backend = new Backend({ env: { FIXITLAB_LAUNCH_TOKEN: 't' } })
  backend.port = server.address().port
  assert.equal(await backend.cleanup(2000), true)
  assert.deepEqual(seen, [['POST', '/api/desktop/shutdown/', 't']])
  server.close()
  assert.equal(await backend.cleanup(500), false, 'an engine that is gone does not block quitting')
})
