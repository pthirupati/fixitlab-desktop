// @vitest-environment node
import { describe, it, expect } from 'vitest'
import {
  resolvePrimarySimFromConsoles,
  consolesInclude,
  normalizeConsoles,
  companionChipsFromConsoles,
  hasDedicatedConsoleSlug,
  isKubernetesVmwareScenario,
  isTerminalOnlyLab,
} from './scenarioConsoles'

describe('scenarioConsoles', () => {
  it('returns null for empty consoles so heuristics stay in control', () => {
    expect(resolvePrimarySimFromConsoles([])).toBeNull()
    expect(resolvePrimarySimFromConsoles(null)).toBeNull()
    expect(resolvePrimarySimFromConsoles(undefined)).toBeNull()
  })

  it('picks the first primary console, skipping terminal/bmc/vmware', () => {
    // A list that starts with the terminal keeps it as the lab screen.
    expect(resolvePrimarySimFromConsoles(['terminal', 'soc'])).toBe('terminal')
    expect(resolvePrimarySimFromConsoles(['azure', 'terminal'])).toBe('azure')
    expect(resolvePrimarySimFromConsoles(['datacenter', 'terminal', 'bmc'])).toBe('datacenter')
    expect(resolvePrimarySimFromConsoles(['vmware', 'terminal'])).toBeNull()
    expect(resolvePrimarySimFromConsoles(['commvault', 'vmware', 'terminal'])).toBe('commvault')
  })

  it('detects companion console membership', () => {
    expect(consolesInclude(['commvault', 'vmware', 'terminal'], 'vmware')).toBe(true)
    expect(consolesInclude(['azure', 'terminal'], 'vmware')).toBe(false)
    expect(normalizeConsoles([' Azure ', 'TERMINAL'])).toEqual(['azure', 'terminal'])
  })

  it('does not promote baremetal/maas when vyos is listed', () => {
    expect(resolvePrimarySimFromConsoles(['vyos', 'terminal', 'baremetal'])).toBeNull()
    expect(resolvePrimarySimFromConsoles(['vyos', 'maas', 'terminal'])).toBeNull()
    expect(resolvePrimarySimFromConsoles(['baremetal', 'terminal'])).toBe('baremetal')
    expect(resolvePrimarySimFromConsoles(['maas', 'terminal'])).toBe('baremetal')
  })

  it('builds companion chips including ai-infra defaults', () => {
    expect(companionChipsFromConsoles(['vyos', 'terminal', 'baremetal'])).toEqual(
      expect.arrayContaining(['vyos', 'baremetal']),
    )
    const ai = companionChipsFromConsoles(['terminal'], { techSlug: 'ai-infra' })
    expect(ai).toEqual(expect.arrayContaining(['baremetal', 'lxd', 'awx', 'datacenter']))
  })
})

describe('hasDedicatedConsoleSlug', () => {
  it('recognises the otel-* and mesh-* console labs even when the payload carries no consoles', () => {
    expect(hasDedicatedConsoleSlug({ slug: 'otel-sdk-sampler-not-parentbased' })).toBe(true)
    expect(hasDedicatedConsoleSlug({ slug: 'mesh-mirror-shadow-traffic' })).toBe(true)
  })
  it('does not capture other technologies or the retired academy clones', () => {
    expect(hasDedicatedConsoleSlug({ slug: 'academy-opentelemetry-001-learn-traces' })).toBe(false)
    expect(hasDedicatedConsoleSlug({ slug: 'prom-scrape-port-down' })).toBe(false)
    expect(hasDedicatedConsoleSlug({})).toBe(false)
    expect(hasDedicatedConsoleSlug(null)).toBe(false)
  })
})

describe('Kubernetes labs with a VMware step', () => {
  const lab = { cross_technology: true, simulation_type: 'kubernetes', technology: { slug: 'kubernetes' } }

  it('keeps the Kubernetes console (and its editor) as the primary surface', () => {
    expect(isKubernetesVmwareScenario(lab)).toBe(true)
  })

  it('leaves other labs to the normal console selection', () => {
    expect(isKubernetesVmwareScenario({ ...lab, cross_technology: false })).toBe(false)
    expect(isKubernetesVmwareScenario({ ...lab, technology: { slug: 'linux' } })).toBe(false)
    expect(isKubernetesVmwareScenario({ ...lab, simulation_type: 'generic' })).toBe(false)
    expect(isKubernetesVmwareScenario(null)).toBe(false)
  })
})

describe('isTerminalOnlyLab', () => {
  it('reads the tag in either payload shape and ignores other labs', () => {
    expect(isTerminalOnlyLab({ tags: [{ name: 'terminal-lab', slug: 'terminal-lab' }] })).toBe(true)
    expect(isTerminalOnlyLab({ tags: ['aws', 'terminal-lab'] })).toBe(true)
    expect(isTerminalOnlyLab({ tags: [{ name: 'aws' }] })).toBe(false)
    expect(isTerminalOnlyLab(undefined)).toBe(false)
  })
})
