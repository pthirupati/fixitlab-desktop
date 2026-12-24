'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { updateEnv, QUIT_FOR_UPDATE_RE } = require('../src/backend')

test('only an installed app tells the engine how to replace it', () => {
  assert.deepStrictEqual(updateEnv({ isPackaged: false, execPath: '/x', pid: 1, args: [] }), {})
  const env = updateEnv({ isPackaged: true, execPath: '/A.app/Contents/MacOS/A', pid: 42, args: ['--flag'], env: {} })
  assert.deepStrictEqual(env, { FIXITLAB_APP_EXEC: '/A.app/Contents/MacOS/A', FIXITLAB_APP_PID: '42', FIXITLAB_APP_ARGS: '["--flag"]', FIXITLAB_APP_DATA_OVERRIDE: '' })
})

test('the quit request is a whole line, not any log text that mentions it', () => {
  assert.ok(QUIT_FOR_UPDATE_RE.test('FIXITLAB_QUIT_FOR_UPDATE\n'))
  assert.ok(!QUIT_FOR_UPDATE_RE.test('GET /x?FIXITLAB_QUIT_FOR_UPDATE 404\n'))
})
