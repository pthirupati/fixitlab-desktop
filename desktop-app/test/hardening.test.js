'use strict'
const test = require('node:test')
const assert = require('node:assert')
const pkg = require('../package.json')

test('packaged builds flip the Electron fuses', () => {
  const f = pkg.build.electronFuses
  assert.equal(f.enableNodeOptionsEnvironmentVariable, false)
  assert.equal(f.enableNodeCliInspectArguments, false)
  assert.equal(f.onlyLoadAppFromAsar, true)
  assert.equal(f.grantFileProtocolExtraPrivileges, false)
  assert.equal(f.runAsNode, true) // JavaScript labs are graded by the app's own binary
})

test('Electron is a supported major', () => {
  assert.ok(Number(pkg.devDependencies.electron.replace('^', '').split('.')[0]) >= 43)
})
