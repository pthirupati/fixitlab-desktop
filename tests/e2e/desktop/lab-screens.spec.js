// @ts-check
// A sample of each lab family: start it, see that its screen opens with no error, and keep a picture of it. The choice of
// screen for the whole catalogue is checked by backend/tests/test_lab_screens.py.
const { test, expect } = require('@playwright/test')

const SAMPLE = [
  // Consoles the scenario lists, which the lab page used to guess.
  'academy-opentelemetry-010-integration-slos', 'academy-service-mesh-010-integration-failover', 'academy-opentelemetry-001-learn-traces', 'academy-service-mesh-001-learn-sidecar',
  'academy-aws-001-learn-ec2', 'academy-azure-001-learn-virtual-machines', 'academy-gcp-001-learn-compute-engine',
  'academy-docker-001-learn-images-layers', 'academy-grafana-001-learn-datasources', 'academy-prometheus-001-learn-scrape-config',
  'academy-vmware-001-learn-vm-lifecycle', 'academy-openstack-001-learn-nova', 'academy-terraform-001-learn-providers',
  'academy-windows-001-learn-active-directory', 'academy-wireshark-001-learn-filters', 'academy-nmap-001-learn-tcp-scan',
  'academy-peoplesoft-001-learn-pia-navigation', 'academy-networking-001-learn-routing', 'academy-soc-001-learn-siem',
  'academy-kubernetes-001-learn-pods', 'academy-database-001-learn-backup',
  // GPU, bare metal and AI infrastructure.
  'nv-driver-rollback', 'amd-apt-broken-upgrade', 'gn-driver-cuda-too-old', 'academy-gpu-001-learn-drivers',
  'academy-baremetal-001-learn-ipmi', 'ai-infra-awx-maas-deploy-h100', 'academy-ai-infra-007-automation-pxe',
  // Terminal-graded labs.
  'vm-question-pending', 'net-static-route-typo', 'soc-brute-force-block-ip', 'sh-args-quoting-greet',
]

// Solved on the screen the lab opens: these opened another screen before.
const SOLVE = {
  'nv-dcgm-profiling-metrics': ['dcgmi dmon -e 1002,1004 -c 1', 'dcgmi profile --resume',
    'dcgmproftester12 --no-dcgm-validation -t 1004 -d 30', 'dcgmi dmon -e 1004 -c 3'],
  'amd-partition-cpx-nps4': ['amd-smi partition', 'amd-smi process', 'pkill -f reindex', 'amd-smi set -g all -C CPX',
    'amd-smi set -g all -M NPS4', 'modprobe -r amdgpu', 'modprobe amdgpu', 'amd-smi list'],
}

test.beforeAll(async ({ request }) => {
  const setup = await request.post('/api/desktop/setup/', { data: { setup_complete: true, lab_runtime: 'simulation', version_report: 'no' } })
  expect(setup.ok()).toBeTruthy()
})

async function start(page, slug) {
  await page.goto(`/scenarios/${slug}`)
  const skip = page.getByRole('button', { name: 'Skip for now' })
  const button = page.getByRole('button', { name: /Start Lab|Launch Again|Resume Lab/ }).first()
  await expect(skip.or(button).first()).toBeVisible()
  if (await skip.isVisible()) await skip.click()
  await button.click()
  // A vSphere lab redirects straight on to its own console, possibly before this looks.
  await expect(page).toHaveURL(/\/lab\/|\/vmware-sim\?/)
}

async function stop(page) {
  const id = /\/lab\/([^/?#]+)/.exec(page.url())?.[1]
  if (!id) return
  await page.getByRole('button', { name: /Stop/ }).first().click({ timeout: 5000 }).catch(() => {})
  await page.getByRole('button', { name: 'Stop Lab' }).last().click({ timeout: 5000 }).catch(() => {})
  await page.waitForTimeout(500)
}

for (const slug of SAMPLE) {
  test(`screen: ${slug}`, async ({ page }) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await start(page, slug)
    await page.waitForTimeout(5000) // the console is loaded after the page
    await page.screenshot({ path: `results-screens/${slug}.png` })
    await expect(page.getByText(/Lab environment error|Something went wrong/)).toHaveCount(0)
    expect(errors).toEqual([])
    await stop(page)
  })
}

for (const [slug, commands] of Object.entries(SOLVE)) {
  test(`solve on its own screen: ${slug}`, async ({ page }) => {
    await start(page, slug)
    const input = page.getByTestId('gpu-terminal-input')
    if (!(await input.isVisible().catch(() => false))) {
      await page.getByRole('tab', { name: 'Terminal' }).or(page.getByRole('button', { name: 'Terminal', exact: true })).first().click()
    }
    for (const line of commands) {
      await input.fill(line)
      await input.press('Enter')
      await expect(input).toBeEnabled()
      await expect(input).toHaveValue('')
    }
    await page.screenshot({ path: `results-screens/${slug}-before-check.png` })
    const graded = page.waitForResponse((r) => r.url().includes('/validate/') && r.request().method() === 'POST')
    await page.getByRole('button', { name: 'Check', exact: true }).first().click()
    const result = await (await graded).json()
    await page.screenshot({ path: `results-screens/${slug}-checked.png` })
    expect(result.passed, JSON.stringify(result)).toBe(true)
  })
}
