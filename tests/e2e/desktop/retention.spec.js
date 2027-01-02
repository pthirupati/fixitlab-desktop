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
  await page.getByRole('navigation', { name: 'Progress pages' }).getByRole('link', { name: 'Skill map' }).click();
  const disk = page.getByTestId('skill-disk');
  await expect(disk).toContainText('Not enough data: 1 graded lab');
  await disk.getByText('Evidence (1 graded)').click();
  await expect(disk).toContainText('not passed, 1 failed check');
});

// The lab's own reference, typed after its change is approved.
const ACL_FIX = [
  'chg raise --wait actions=access',
  'usermod -aG atlas-dev dana',
  'setfacl -R -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas',
  'setfacl -R -d -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas',
  'chmod -R o-rwx /srv/projects/atlas',
];

async function type(page, lines) {
  await page.locator('.xterm').first().click();
  for (const line of lines) {
    await page.keyboard.type(line);
    await page.keyboard.press('Enter');
    await page.waitForTimeout(400);
  }
}

test('after-pass review: the reference beside what was typed', async ({ page }) => {
  await startLab(page, 'lx-acl-shared-dir');
  await type(page, ['touch /tmp/not-needed', ...ACL_FIX]);
  const result = await check(page);
  expect(result.passed, JSON.stringify(result)).toBe(true);
  await page.getByRole('link', { name: 'Compare with the reference solution' }).click();
  await expect(page.getByTestId('review-reference')).toContainText('setfacl -R -m');
  await expect(page.getByTestId('review-yours')).toContainText('usermod -aG atlas-dev dana');
  await expect(page.getByTestId('review-extra')).toContainText('touch /tmp/not-needed');
});

test('incident record: saved as a local file that says it is practice', async ({ page }) => {
  await open(page, '/handled');
  await expect(page.getByTestId('handled-statement')).toContainText('modelled environment');
  await expect(page.getByRole('link', { name: 'Shared Project Directory: Team Write, Contractor Read-Only' })).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Save as web page' }).click();
  const file = await (await download).createReadStream();
  let text = '';
  for await (const chunk of file) text += chunk;
  expect(text).toContain('practice in a modelled environment');
  expect(text).toContain('Shared Project Directory');
  expect(text).not.toContain('setfacl');
});

test('shift: queue, a page while working, an unverified close, and the handover', async ({ page }) => {
  test.setTimeout(240_000);
  await open(page, '/shift');
  await page.getByRole('button', { name: 'Start a shift' }).click();
  const tickets = page.getByTestId('shift-ticket');
  await expect(tickets).toHaveCount(3);
  await tickets.first().getByRole('button', { name: 'Start work' }).click();
  await expect(page).toHaveURL(/\/lab\//);
  // The queue is drawn at random: a product console has no shell to type in, and is paged by time instead.
  const shell = await page.locator('.xterm-rows').first().filter({ hasText: /[#$]/ })
    .waitFor({ timeout: 20_000 }).then(() => true, () => false);
  if (shell) await type(page, ['df -h', 'id', 'uptime']);
  // The pager goes off on the lab screen.
  await expect(page.getByTestId('shift-page')).toBeVisible({ timeout: 120_000 });
  // It takes its own strip: page tabs elsewhere stay clickable while it is up.
  await page.goto('/lab-history');
  await expect(page.getByTestId('shift-page')).toBeVisible();
  await page.getByRole('navigation', { name: 'Progress pages' }).getByRole('link', { name: 'Skill map' }).click({ trial: true, timeout: 5000 });
  await page.getByTestId('shift-page').getByRole('button', { name: 'Leave it in the queue' }).click();
  await expect(page.getByTestId('shift-page')).toBeHidden();
  await open(page, '/shift');
  await expect(tickets).toHaveCount(4);
  await page.getByRole('button', { name: 'Close without checking' }).first().click();
  await expect(page.getByText('Closed without a check').first()).toBeVisible();
  await page.getByLabel('Handover note').fill('One ticket closed without a check.');
  await page.getByRole('button', { name: 'Hand over and end the shift' }).click();
  await expect(page.getByTestId('last-handover')).toContainText('closed without a check');
  await page.getByRole('button', { name: 'Start a shift' }).click();
  await expect(page.getByTestId('handover-in')).toContainText('One ticket closed without a check.');
});
