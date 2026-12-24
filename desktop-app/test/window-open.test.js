const test = require('node:test')
const assert = require('node:assert')
const { windowOpenTarget } = require('../src/security')

test('app links stay in one window, web links leave, everything else is refused', () => {
  assert.equal(windowOpenTarget('http://127.0.0.1:8801/labs/1', 8801), 'navigate')
  assert.equal(windowOpenTarget('http://127.0.0.1:8801/tutorials/x', 8801, 'http://127.0.0.1:8801/interviews/room/1'), 'navigate')
  assert.equal(windowOpenTarget('http://127.0.0.1:8801/lab/9', 8801, 'http://127.0.0.1:8801/dashboard'), 'navigate')
  assert.equal(windowOpenTarget('http://127.0.0.1:8801/lab/9', 8801, 'http://127.0.0.1:8801/interviews/room/1'), 'window')
  assert.equal(windowOpenTarget('about:blank', 8801), 'window')
  assert.equal(windowOpenTarget('https://github.com/x', 8801), 'external')
  for (const bad of ['http://127.0.0.1:9999/', 'http://evil.com/', 'file:///etc/passwd', 'data:text/html,x']) {
    assert.equal(windowOpenTarget(bad, 8801), 'deny', bad)
  }
})
