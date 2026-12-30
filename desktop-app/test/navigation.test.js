'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { menuTemplate, actionScript } = require('../src/menu')
const { zoomLevel } = require('../src/windowState')

test('the Go menu offers back, forward, find and the palette without taking any keys', () => {
  const seen = []
  const go = menuTemplate({ isMac: false, go: () => {}, act: (name) => seen.push(name) }).find((m) => m.label === 'Go')
  go.submenu.filter((i) => i.click).forEach((i) => i.click())
  assert.deepStrictEqual(seen, ['back', 'forward', 'find', 'palette'])
  assert.ok(go.submenu.every((i) => !i.accelerator))
})

test('the action script quotes its name', () => {
  assert.ok(actionScript("a'b").includes(JSON.stringify("a'b")))
})

test('a damaged zoom file means actual size', () => {
  for (const bad of [null, {}, { level: 'x' }, { level: 99 }]) assert.strictEqual(zoomLevel(bad), 0)
  assert.strictEqual(zoomLevel({ level: 1.5 }), 1.5)
})
