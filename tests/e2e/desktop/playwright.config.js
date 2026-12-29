// @ts-check
// Browser journeys against the desktop app as it is run: the built web app served by the local engine.
// Start it first (see .github/workflows/checks.yml, job "browser-journeys"), then: npx playwright test -c .
const { defineConfig, devices } = require('@playwright/test');

module.exports = defineConfig({
  testDir: '.',
  workers: 1, // one learner, one database
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: [['list']],
  use: {
    ...devices['Desktop Chrome'],
    viewport: { width: 1440, height: 1000 },
    baseURL: process.env.BASE_URL || 'http://127.0.0.1:8765',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  outputDir: 'results',
});
