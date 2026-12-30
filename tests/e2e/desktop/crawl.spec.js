// @ts-check
// Walks every screen of the app: each route the router declares without a parameter, and one of each kind that has
// one (followed from the links on those screens). A screen that throws, shows an error boundary or is "not found"
// fails. Also run against the packaged engine by .github/workflows/release.yml.
const fs = require('node:fs')
const path = require('node:path')
const { test, expect } = require('@playwright/test')

const ROUTER = fs.readFileSync(path.join(__dirname, '../../../frontend/src/router/AppRouter.jsx'), 'utf8')
const ROUTES = [...ROUTER.matchAll(/<Route path="(\/[^"*]*)"/g)].map((m) => m[1])
const STATIC = [...new Set(['/', ...ROUTES.filter((r) => !r.includes(':'))])]
// Kinds of page reached by a link rather than typed: the first link of each is followed.
const LINKED = ['technologies', 'scenarios', 'tutorials', 'certifications', 'playgrounds', 'journeys', 'projects']

test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', { data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no' } })
  expect(setup.ok()).toBeTruthy()
})

test('every screen opens without an error', async ({ page }) => {
  test.setTimeout(10 * 60_000)
  expect(STATIC.length).toBeGreaterThan(25)
  const problems = []
  let current = ''
  page.on('pageerror', (error) => problems.push(`${current}: ${error.message}`))
  const linked = new Map()

  const visit = async (route) => {
    current = route
    await page.goto(route)
    const skip = page.getByRole('button', { name: 'Skip for now' })
    await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {}) // some screens keep polling
    if (await skip.isVisible()) await skip.click()
    await expect(page.getByText('Loading...', { exact: true })).toHaveCount(0)
    // A lazy screen can still be blank when the network goes quiet: give it time before calling it empty.
    await expect.poll(async () => (await page.locator('body').innerText()).trim().length, { timeout: 20_000 })
      .toBeGreaterThanOrEqual(20).catch(() => {})
    const text = await page.locator('body').innerText()
    if (text.trim().length < 20) problems.push(`${route}: the screen is empty`)
    for (const bad of ['Something went wrong', 'Lab environment error', 'Page not found']) {
      if (text.includes(bad)) problems.push(`${route}: shows "${bad}"`)
    }
    for (const href of await page.locator('a[href^="/"]').evaluateAll((all) => all.map((a) => a.getAttribute('href')))) {
      const [, kind, rest] = (href || '').split('/')
      if (rest && LINKED.includes(kind) && !STATIC.includes(href) && !linked.has(kind)) linked.set(kind, href)
    }
  }

  for (const route of STATIC) await visit(route)
  for (const route of [...linked.values()]) await visit(route)
  expect(problems).toEqual([])
})
