'use strict'
const test = require('node:test')
const assert = require('node:assert')
const { isSafeExternalUrl, isSupportMailto } = require('../src/security')
const { menuTemplate, navigateScript } = require('../src/menu')

test('mail links are allowed only to the support addresses', () => {
  for (const ok of ['mailto:fixitlab.techsupport@gmail.com', 'mailto:fixitlab.admin@gmail.com?subject=Hi&body=a%0Ab',
    'mailto:piracy.fixitlab@gmail.com?subject=x']) assert.ok(isSupportMailto(ok), ok)
  for (const bad of ['mailto:someone@example.com', 'mailto:fixitlab.admin@gmail.com,x@example.com',
    'mailto:fixitlab.admin@gmail.com?bcc=x@example.com', 'mailto:fixitlab.admin@gmail.com?attach=/etc/passwd',
    'mailto:?to=x@example.com', 'file:///etc/passwd', 'javascript:alert(1)', 'nonsense']) assert.ok(!isSupportMailto(bad), bad)
  assert.ok(!isSafeExternalUrl('mailto:fixitlab.admin@gmail.com'))
})

test('the Help menu opens the in-app pages', () => {
  const seen = []
  const help = menuTemplate({ isMac: false, go: (p) => seen.push(p) }).find((m) => m.role === 'help')
  help.submenu.filter((i) => i.click).forEach((i) => i.click())
  assert.deepStrictEqual(seen, ['/support', '/faq', '/desktop?check=1', '/about'])
})

test('navigation script quotes the path', () => {
  assert.ok(navigateScript("/a'b").includes(JSON.stringify("/a'b")))
})
