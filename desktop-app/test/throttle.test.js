'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { EventEmitter } = require('node:events')
const { needsFullSpeed, followRoute } = require('../src/throttle')

const app = 'http://127.0.0.1:8765'

test('only interview pages run at full speed while hidden', () => {
  assert.equal(needsFullSpeed(`${app}/interviews/room/7`), true)
  assert.equal(needsFullSpeed(`${app}/lab/7`), false)
  assert.equal(needsFullSpeed('data:text/html,hello'), false)
  assert.equal(needsFullSpeed('not a url'), false)
})

test('throttling follows the route, including changes inside the page', () => {
  const contents = new EventEmitter()
  const seen = []
  contents.setBackgroundThrottling = (allowed) => seen.push(allowed)
  followRoute(contents)
  contents.emit('did-navigate', {}, `${app}/`)
  contents.emit('did-navigate-in-page', {}, `${app}/interviews/round/3`, true)
  contents.emit('did-navigate-in-page', {}, 'about:blank', false) // a frame, ignored
  contents.emit('did-navigate-in-page', {}, `${app}/dashboard`, true)
  assert.deepEqual(seen, [true, false, true])
})
