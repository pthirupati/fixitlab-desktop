// For tests/test_lab_screens.py: reads the lab page payloads from stdin and prints, for each lab, the screen the lab page
// opens and the consoles it offers. It runs the app's own choice (frontend/src/utils/labSurface.js).
import { text } from 'node:stream/consumers'
import { resolveLabSurface, opensVmwareApp } from '../../../frontend/src/utils/labSurface.js'
import { resolvePrimarySimFromConsoles, normalizeConsoles } from '../../../frontend/src/utils/scenarioConsoles.js'

const out = {}
for (const scenario of JSON.parse(await text(process.stdin))) {
  // The desktop app opens every technology, so no console is locked.
  const s = resolveLabSurface(scenario, { techSubs: { complimentary_access: true } })
  const screen = opensVmwareApp(scenario) ? 'vmware'
    : s.isPromptLab ? 'prompt'
      : s.isCodingLab ? 'coding'
        : (s.isSimPrimaryLab && s.primarySimKind) || 'terminal'
  const offered = new Set([screen, ...(scenario.crosstech_consoles || []), ...s.floatingCompanionChips])
  if (s.showVmwareCompanionLink || s.showSimVmwareLink) offered.add('vmware')
  if (s.showDatacenterLink) offered.add('datacenter')
  if (s.showHostedAwsLink) offered.add('aws')
  if (s.showHostedAzureLink) offered.add('azure')
  if (s.showHostedGcpLink) offered.add('gcp')
  if (s.isCrossTechMonitoring) offered.add('monitoring')
  // Every console screen has a "Lab terminal" button.
  if (!['coding', 'prompt', 'vmware'].includes(screen)) offered.add('terminal')
  const listed = normalizeConsoles(scenario.consoles)
  out[scenario.slug] = {
    screen,
    offered: [...offered],
    // The screen the scenario's own list asks for; null when the lab lists none or has its own cross-technology list.
    declared: listed.length && !(scenario.crosstech_consoles || []).length && !scenario.cross_technology
      ? resolvePrimarySimFromConsoles(listed) || (listed[0] === 'vmware' ? 'vmware' : 'terminal') : null,
  }
}
process.stdout.write(JSON.stringify(out))
