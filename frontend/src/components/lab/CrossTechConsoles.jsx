import { useEffect, useRef } from 'react'
import { ExternalLink, Terminal } from 'lucide-react'
import LazySimPanel from './LazySimPanel'
import {
  LazyAwsLabOverlay, LazyAwxSimulator, LazyAzureConsole, LazyBaremetalSimulator, LazyCicdPipelineSim,
  LazyDatacenterSimulator, LazyGcpConsole, LazyK8sConsole, LazyLxdConsole, LazyMonitoringSimulator, LazyTerraformSimulator,
} from './labSimLoader'
import { openVmwarePanel } from '../../store/sidePanelStore'

/* A cross-technology lab is one ticket with a part in several tools. The terminal stays the lab's own screen and every
   console the ticket names opens over it: the same consoles (and editors) the single-technology labs use. */

// `embedded` follows what each console expects when it is shown over the terminal (see LabRunner's companion overlays).
const CONSOLES = {
  k8s: { label: 'Kubernetes', Sim: LazyK8sConsole, embedded: true },
  awx: { label: 'AWX', Sim: LazyAwxSimulator, embedded: true },
  cicd: { label: 'CI/CD', Sim: LazyCicdPipelineSim, embedded: false },
  monitoring: { label: 'Monitoring', Sim: LazyMonitoringSimulator, embedded: false },
  terraform: { label: 'Terraform', Sim: LazyTerraformSimulator, embedded: false },
  aws: { label: 'AWS', Sim: LazyAwsLabOverlay, embedded: false },
  azure: { label: 'Azure', Sim: LazyAzureConsole, embedded: false },
  gcp: { label: 'GCP', Sim: LazyGcpConsole, embedded: false },
  baremetal: { label: 'MAAS', Sim: LazyBaremetalSimulator, embedded: false },
  lxd: { label: 'LXD', Sim: LazyLxdConsole, embedded: false },
  datacenter: { label: 'Datacenter', Sim: LazyDatacenterSimulator, embedded: false },
  vmware: { label: 'vCenter' }, // opens in the app's side panel, like every other vCenter link
}

export function crossTechConsoles(scenario) {
  return Array.isArray(scenario?.crosstech_consoles) ? scenario.crosstech_consoles : []
}

export default function CrossTechConsoles({
  consoles, active, onOpen, onClose, sessionId, scenario, overlayClassName, chromeProps = {}, terminalProps = {},
}) {
  const kinds = consoles.filter((k) => CONSOLES[k])
  const listed = kinds.join(',')
  const slug = scenario?.slug || ''

  const open = (kind) => {
    if (kind === 'vmware') openVmwarePanel(sessionId, slug)
    else onOpen(kind)
  }

  // A lab whose ticket has no part on a server starts on its first console.
  const openedRef = useRef('')
  useEffect(() => {
    if (!sessionId || openedRef.current === sessionId) return
    openedRef.current = sessionId
    const first = kinds.find((k) => CONSOLES[k].Sim)
    if (first && !consoles.includes('terminal')) onOpen(first)
  }, [sessionId, listed]) // eslint-disable-line react-hooks/exhaustive-deps

  // "Open in the cloud console" after a terraform apply asks for a console by name.
  useEffect(() => {
    const onAsk = (ev) => {
      const kind = ev?.detail?.kind
      const cloud = ['aws', 'azure', 'gcp'].includes(kind) && listed.split(',').includes('terraform')
      if (CONSOLES[kind]?.Sim && (cloud || listed.split(',').includes(kind))) onOpen(kind)
    }
    window.addEventListener('fixitlab:open-companion', onAsk)
    return () => window.removeEventListener('fixitlab:open-companion', onAsk)
  }, [listed, onOpen])

  const current = CONSOLES[active]
  const chip = 'inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[10px] font-semibold'
  return (
    <>
      {current?.Sim && (
        <div className={overlayClassName} data-testid={`crosstech-overlay-${active}`}>
          <LazySimPanel
            key={active}
            Sim={current.Sim}
            label={current.label}
            sessionId={sessionId}
            scenario={scenario}
            embedded={current.embedded}
            onExit={onClose}
            onToggleTerminal={onClose}
            {...(active === 'monitoring' ? { flavor: 'prometheus' } : {})}
            {...(active === 'terraform' ? terminalProps : {})}
            {...chromeProps}
          />
        </div>
      )}
      <div
        className="fixed bottom-3 left-1/2 -translate-x-1/2 z-[90] max-w-[96vw] flex flex-wrap items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-white/10 shadow-lg bg-surface-950/95"
        role="toolbar"
        aria-label="Lab consoles"
      >
        <span className="text-[9px] uppercase tracking-wider text-surface-400 font-semibold px-1">This ticket</span>
        <button type="button" onClick={onClose} aria-pressed={!current}
          className={`${chip} ${current ? 'border-surface-600 text-surface-300' : 'border-accent-cyan text-accent-cyan'}`}>
          <Terminal size={11} /> Terminal
        </button>
        {kinds.map((kind) => (
          <button key={kind} type="button" onClick={() => open(kind)} aria-pressed={active === kind}
            className={`${chip} ${active === kind ? 'border-accent-cyan text-accent-cyan' : 'border-surface-600 text-surface-300 hover:text-white'}`}>
            <ExternalLink size={11} /> Open {CONSOLES[kind].label}
          </button>
        ))}
      </div>
    </>
  )
}
