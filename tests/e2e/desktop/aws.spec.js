// @ts-check
// The AWS console inside a lab: open it, go to EC2 and to S3, with no error boundary.
const { test, expect } = require('@playwright/test')

test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', { data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no' } })
  expect(setup.ok()).toBeTruthy()
})

test('AWS lab: the console opens, and so do EC2 and S3', async ({ page }) => {
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/scenarios/academy-aws-001-learn-ec2')
  const skip = page.getByRole('button', { name: 'Skip for now' })
  const start = page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first()
  await expect(skip.or(start)).toBeVisible()
  if (await skip.isVisible()) await skip.click()
  await start.click()
  await expect(page).toHaveURL(/\/lab\//)
  await page.getByRole('button', { name: 'Open AWS' }).click()
  const search = page.getByRole('textbox', { name: /Search for services/ })
  await expect(search).toBeVisible()
  const broken = page.getByText(/Lab environment error|Something went wrong/)
  for (const [term, heading] of [['EC2', /EC2|Instances|Resources/], ['S3', /buckets|Amazon S3/i]]) {
    await search.fill(term)
    await search.press('Enter')
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible()
    await expect(broken).toHaveCount(0)
  }
  expect(errors).toEqual([])
})
