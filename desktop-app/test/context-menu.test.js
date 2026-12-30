const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { contextMenuTemplate } = require('../src/contextMenu')

const roles = (items) => items.filter((i) => i.role).map((i) => `${i.role}${i.enabled === false ? ' off' : ''}`)

test('a text field or terminal offers cut, copy, paste and select all', () => {
  const items = contextMenuTemplate({ isEditable: true, editFlags: { canPaste: true, canSelectAll: true } })
  assert.deepEqual(roles(items), ['cut off', 'copy off', 'paste', 'selectAll'])
})

test('selected page text offers copy; an empty spot offers nothing', () => {
  assert.deepEqual(roles(contextMenuTemplate({ selectionText: 'kubectl get pods' })), ['copy', 'selectAll'])
  assert.deepEqual(contextMenuTemplate({ selectionText: '  ' }), [])
  assert.deepEqual(contextMenuTemplate(), [])
})

test('every window gets the menu', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'src', 'main.js'), 'utf8')
  const guard = main.slice(main.indexOf('function guardContents'), main.indexOf('function lockDownWindow'))
  assert.match(guard, /contents\.on\('context-menu'/)
  assert.match(guard, /contextMenuTemplate\(params\)/)
})
