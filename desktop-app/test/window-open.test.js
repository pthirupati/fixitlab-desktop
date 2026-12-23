const test = require('node:test')
const assert = require('node:assert')
const { windowOpenTarget } = require('../src/security')

test('app pages open as app windows, web links leave, everything else is refused', () => {
  assert.equal(windowOpenTarget('http://127.0.0.1:8801/labs/1', 8801), 'window')
  assert.equal(windowOpenTarget('about:blank', 8801), 'window')
  assert.equal(windowOpenTarget('https://github.com/x', 8801), 'external')
  for (const bad of ['http://127.0.0.1:9999/', 'http://evil.com/', 'file:///etc/passwd', 'data:text/html,x']) {
    assert.equal(windowOpenTarget(bad, 8801), 'deny', bad)
  }
})
