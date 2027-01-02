// @ts-check
// Journeys for the pages built on the learner's own records: skill map, after-pass review, incident export, shift mode.
const { test, expect } = require('@playwright/test');

test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', { data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no' } });
  expect(setup.ok()).toBeTruthy();
});

let pageErrors = [];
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

async function check(page) {
  const graded = page.waitForResponse((r) => r.url().includes('/validate/') && r.request().method() === 'POST');
  await page.getByRole('button', { name: /^Check( Solution)?$/ }).first().click();
  return (await graded).json();
}

async function startLab(page, slug) {
  await open(page, `/scenarios/${slug}`);
  await page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first().click();
  await expect(page).toHaveURL(/\/lab\//);
  await expect(page.locator('.xterm-rows').first()).toContainText(/[#$]/);
}

test('skill map: a failed check shows as evidence and is not yet a judgement', async ({ page }) => {
  await startLab(page, 'disk-full');
  expect((await check(page)).passed).toBe(false);
  await open(page, '/lab-history');
  await page.getByRole('navigation', { name: 'Your work' }).getByRole('link', { name: 'Skill map' }).click();
  const disk = page.getByTestId('skill-disk');
  await expect(disk).toContainText('Not enough data: 1 graded lab');
  await disk.getByText('Evidence (1 graded)').click();
  await expect(disk).toContainText('not passed, 1 failed check');
});
