// @ts-check
const { test, expect } = require('@playwright/test');

const REG = 'registry.local:5000';

test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', { data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no' } });
  expect(setup.ok()).toBeTruthy();
});

// Everything the page throws is a failure of the journey, not just what the journey looks at.
let pageErrors = [];
test.beforeEach(async ({ page }) => {
  pageErrors = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
});
test.afterEach(() => expect(pageErrors).toEqual([]));

async function open(page, path) {
  await page.goto(path);
  const skip = page.getByRole('button', { name: 'Skip for now' });
  const main = page.locator('main, [data-testid="k8s-workspace"]').first();
  await expect(skip.or(main).first()).toBeVisible();
  if (await skip.isVisible()) await skip.click();
}

test('own cluster: build and deploy, open it in the browser, edit, release again', async ({ page }) => {
  await open(page, '/kubernetes');
  const input = page.getByTestId('k8s-terminal-input');
  const output = page.getByTestId('k8s-terminal-output');
  const run = async (line, expected) => {
    await input.fill(line);
    await input.press('Enter');
    await expect(output).toContainText(expected);
    await expect(input).toBeEnabled();
  };
  await run(`docker build -t ${REG}/web:v1 static-site && docker push ${REG}/web:v1 && kubectl apply -f static-site/k8s/`,
    'service/web created');

  const openSite = async (text) => {
    await page.getByRole('button', { name: 'Lab Browser' }).click();
    const browser = page.getByTestId('k8s-lab-browser');
    await expect(async () => {
      await browser.locator('button[title*="LoadBalancer"]').first().click({ timeout: 2000 });
      await expect(page.frameLocator('iframe[title="Deployed application"]').locator('h1')).toHaveText(text, { timeout: 3000 });
    }).toPass({ timeout: 45_000 });
  };
  await openSite('Hello from my cluster');

  await page.getByTestId('k8s-dock-manifest').click();
  await page.getByRole('button', { name: 'static-site/html/index.html' }).click();
  const editor = page.getByTestId('k8s-manifest-text');
  await expect(editor).toHaveValue(/Hello from my cluster/);
  await editor.fill((await editor.inputValue()).replace('Hello from my cluster', 'Second release'));
  await page.getByTestId('k8s-manifest-editor').getByRole('button', { name: 'Save' }).click();
  await page.getByTestId('k8s-dock-terminal').click();
  await run(`docker build -t ${REG}/web:v2 static-site && docker push ${REG}/web:v2`, 'v2: digest');
  await run(`kubectl set image deployment/web web=${REG}/web:v2`, 'deployment.apps/web image updated');
  await openSite('Second release');

  // The cluster is still there after leaving and coming back.
  await open(page, '/dashboard');
  await open(page, '/kubernetes');
  await run('kubectl get deployment web', '2/2');
});

test('lesson: run the command, have the server check it, and keep the result', async ({ page }) => {
  await open(page, '/tutorials/learn/linux-permissions');
  await expect(page.getByText(/^0 of \d+ steps verified/)).toBeVisible();
  const command = page.getByRole('textbox', { name: 'Command' });
  await command.fill('chmod 750 /opt/deploy/deploy.sh');
  await command.press('Enter');
  await expect(page.getByRole('log', { name: 'Terminal output' })).toContainText('chmod 750');
  const step = page.locator('li', { hasText: 'Put in terminal' }).or(page.locator('li', { hasText: 'Show a hint' }));
  const buttons = step.getByRole('button', { name: 'Check my work' });
  // Where each check button sits relative to the first: a check's answer must not move any of them.
  const spacing = () => page.getByRole('button', { name: /^(Check my work|Checking…)$/ })
    .evaluateAll((all) => all.map((b) => Math.round(b.getBoundingClientRect().top - all[0].getBoundingClientRect().top)));
  await expect(page.locator('ol button', { hasText: 'Check my work' }).first()).toBeVisible();
  const before = await spacing();
  // The step this command completes is found by checking; the others answer with what is still missing.
  for (let i = 0; i < await buttons.count(); i += 1) {
    // Wait for the answer, so that the next check is made on a settled page.
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/check/') && r.request().method() === 'POST'),
      buttons.nth(i).click(),
    ]);
    await expect(page.getByRole('button', { name: 'Checking…' })).toHaveCount(0);
  }
  await expect(page.getByText(/^[1-9]\d* of \d+ steps verified/)).toBeVisible();
  expect(await spacing()).toEqual(before);
  await page.reload();
  await expect(page.getByText(/^[1-9]\d* of \d+ steps verified/)).toBeVisible();
});

test('security lab: start it, have the check refuse the untouched lab', async ({ page }) => {
  await open(page, '/scenarios/cyr-alert-triage');
  await page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first().click();
  await expect(page).toHaveURL(/\/lab\//);
  const checked = page.waitForResponse((r) => r.url().includes('/validate/'));
  await page.getByRole('button', { name: /^Check( Solution)?$/ }).first().click();
  expect((await (await checked).json()).passed).toBe(false);
  await expect(page.getByText('Validation failed. Keep trying!').first()).toBeVisible();
  await expect(page).toHaveURL(/\/lab\//);
});

// ── vi, with real keys ───────────────────────────────────────────────────
// Type a line, then fix it with arrows, Escape and normal-mode commands; only those keys give the expected file.
async function editInVim(page, editor) {
  const content = editor.locator('.cm-content').first();
  await expect(content).toBeFocused();
  const status = editor.locator('.fx-te-status');
  await page.keyboard.press('i');
  await expect(status).toContainText('-- INSERT --');
  await page.keyboard.type('alpha');
  await page.keyboard.press('Enter');
  await page.keyboard.type('gamma');
  await page.keyboard.press('Escape');
  await expect(status).not.toContainText('-- INSERT --');
  // up a line, to its start, back into insert mode
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('0');
  await page.keyboard.press('i');
  await page.keyboard.type('X');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.type('Y');
  await page.keyboard.press('Control+[');
  // down and to the end, open a line, then undo and redo it
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Shift+A');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.type('m');
  await page.keyboard.press('Escape');
  await page.keyboard.press('o');
  await page.keyboard.type('omega');
  await page.keyboard.press('Escape');
  await page.keyboard.press('u');
  await page.keyboard.press('Control+r');
  await page.keyboard.type(':wq');
  await page.keyboard.press('Enter');
  await expect(editor).toBeHidden();
}
const EDITED = ['XaYlpha', 'gammma', 'omega'];

test('lesson terminal: vi takes arrows and Escape and saves the file', async ({ page }) => {
  await open(page, '/tutorials/learn/linux-permissions');
  const command = page.getByRole('textbox', { name: 'Command' });
  await command.fill('vi /tmp/journey.txt');
  await command.press('Enter');
  const editor = page.getByTestId('term-editor');
  await editInVim(page, editor);
  await command.fill('cat /tmp/journey.txt');
  await command.press('Enter');
  await expect(page.getByRole('log', { name: 'Terminal output' })).toContainText(EDITED.join('\n'));
});

test('cluster terminal: vi saves the manifest file', async ({ page }) => {
  await open(page, '/kubernetes');
  const input = page.getByTestId('k8s-terminal-input');
  await input.fill('vi journey.yaml');
  await input.press('Enter');
  await editInVim(page, page.getByTestId('term-editor'));
  await input.fill('cat journey.yaml');
  await input.press('Enter');
  for (const line of EDITED) await expect(page.getByTestId('k8s-terminal-output')).toContainText(line);
});

test('lab terminal: vi over the terminal, with arrows, Escape and :wq', async ({ page }) => {
  await open(page, '/scenarios/lx-acl-shared-dir');
  await page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first().click();
  await expect(page).toHaveURL(/\/lab\//);
  const screen = page.locator('.xterm-rows').first();
  await expect(screen).toContainText(/[#$]/);
  await page.locator('.xterm').first().click();
  await page.keyboard.type('vi /tmp/journey.txt');
  await page.keyboard.press('Enter');
  await editInVim(page, page.getByTestId('term-editor'));
  await page.locator('.xterm').first().click();
  await page.keyboard.type('clear; cat /tmp/journey.txt');
  await page.keyboard.press('Enter');
  for (const line of EDITED) await expect(screen).toContainText(line);
  // The change button sits above the report button and must not cover it.
  await page.getByRole('button', { name: 'Report a problem with this lab' }).click({ trial: true, timeout: 5000 });
});
