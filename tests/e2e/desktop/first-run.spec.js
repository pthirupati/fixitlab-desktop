// @ts-check
// A new learner: choose a role, come back to the lab from Home, and relax change control in Settings.
const { test, expect } = require('@playwright/test');

let pageErrors = [];
test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', {
    data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no', change_mode: 'enforced' },
  });
  expect(setup.ok()).toBeTruthy();
});
// Later journeys expect change control as shipped.
test.afterAll(async ({ request }) => {
  await request.post('/api/desktop/setup/', { data: { change_mode: 'enforced' } });
});
test.beforeEach(async ({ page }) => {
  pageErrors = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
});
test.afterEach(() => expect(pageErrors).toEqual([]));

async function open(page, path) {
  await page.goto(path);
  const skip = page.getByRole('button', { name: 'Skip for now' });
  const main = page.locator('main').first();
  await expect(skip.or(main).first()).toBeVisible();
  if (await skip.isVisible()) await skip.click();
}

async function startLab(page, slug) {
  await open(page, `/scenarios/${slug}`);
  await page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first().click();
  await expect(page).toHaveURL(/\/lab\//);
  await expect(page.locator('.xterm-rows').first()).toContainText(/[#$]/);
}

// This file sorts after aws.spec.js and crawl.spec.js, which skip the question. Forget that answer to ask it again.
async function forgetProfile(page) {
  const answered = page.waitForRequest((r) => r.url().includes('/account/preferences/'));
  await page.goto('/');
  const request = await answered;
  const headers = { authorization: (await request.allHeaders()).authorization };
  const gone = await page.request.delete(new URL('/api/account/preferences/learner.profile/', request.url()).href, { headers });
  expect(gone.ok()).toBeTruthy();
}

test('first run: choose a role, start a lab, and continue it from Home', async ({ page }) => {
  await forgetProfile(page);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Set up your profile' })).toBeVisible();
  await page.getByRole('radiogroup', { name: 'Role' }).getByRole('radio').first().click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  await expect(page.getByText(/^Lab 1 of \d+ for /)).toBeVisible();

  await startLab(page, 'lx-acl-shared-dir');
  const lab = new URL(page.url()).pathname;
  await open(page, '/');
  const resume = page.getByRole('region', { name: 'Continue where you were' });
  await resume.locator(`a[href="${lab}"]`).click();
  await expect(page).toHaveURL(new RegExp(`${lab}$`));
  await expect(page.locator('.xterm-rows').first()).toContainText(/[#$]/);
});

test('change control: explained without covering the lab, then relaxed in Settings', async ({ page }) => {
  await startLab(page, 'lx-acl-shared-dir');
  // The first-time explanation sits in the lab panel; no floating panel opens by itself.
  await expect(page.locator('#lab-tabpanel').getByText('This lab is a company system')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Change control' })).toHaveCount(0);

  await open(page, '/desktop');
  const modes = page.getByRole('radiogroup', { name: 'Change control' });
  await modes.getByRole('radio', { name: /^Relaxed/ }).click();
  await expect(page.getByText('Change control is relaxed in labs.')).toBeVisible();

  await startLab(page, 'lx-acl-shared-dir');
  await page.getByRole('button', { name: 'Change control relaxed' }).click();
  await expect(page.getByRole('region', { name: 'Change control' })).toContainText('run without an approved change');

  await open(page, '/desktop');
  await modes.getByRole('radio', { name: /^Enforced/ }).click();
  await expect(page.getByText('Change control is relaxed in labs.')).toHaveCount(0);
});
