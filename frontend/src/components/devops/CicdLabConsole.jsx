import { useState } from 'react'
import {
  Activity, Boxes, Cloud, Code2, Database, GitPullRequest, KeyRound, Package, Play, Rocket, Server, Settings, Waves,
} from 'lucide-react'
import LabChromeBar from '../lab/LabChromeBar'
import SimLabTasksPanel from '../sim/shared/SimLabTasksPanel'
import { useSimSession } from '../sim/shared/useSimSession'
import { simPanelRoot } from '../../utils/simLayout'
import { cicdApi } from '../../api/cicd'
import ActionsPanel from './lab/ActionsPanel'
import ArgoPanel from './lab/ArgoPanel'
import CachePanel from './lab/CachePanel'
import ClusterPanel from './lab/ClusterPanel'
import CodePanel from './lab/CodePanel'
import DeliveryPanel from './lab/DeliveryPanel'
import FluxPanel from './lab/FluxPanel'
import HelmPanel from './lab/HelmPanel'
import IamPanel from './lab/IamPanel'
import PullsPanel from './lab/PullsPanel'
import RegistryPanel from './lab/RegistryPanel'
import SettingsPanel from './lab/SettingsPanel'

const ACCENT = '#1f6feb'

const TABS = {
  code: { label: 'Code', icon: Code2, Panel: CodePanel },
  actions: { label: 'Actions', icon: Play, Panel: ActionsPanel },
  pulls: { label: 'Pull requests', icon: GitPullRequest, Panel: PullsPanel },
  settings: { label: 'Settings', icon: Settings, Panel: SettingsPanel },
  cache: { label: 'Caches', icon: Database, Panel: CachePanel },
  registry: { label: 'Registry', icon: Boxes, Panel: RegistryPanel },
  iam: { label: 'IAM', icon: KeyRound, Panel: IamPanel },
  cluster: { label: 'Cluster', icon: Server, Panel: ClusterPanel },
  helm: { label: 'Helm', icon: Package, Panel: HelmPanel },
  argocd: { label: 'Argo CD', icon: Rocket, Panel: ArgoPanel },
  flux: { label: 'Flux', icon: Waves, Panel: FluxPanel },
  delivery: { label: 'Delivery', icon: Activity, Panel: DeliveryPanel },
}

/**
 * Console of the graded CI/CD and GitOps labs. Everything shown is derived by the backend from the repository, runs, settings and
 * cluster; the only controls are the ones a person has on GitHub, the registry and cloud consoles, kubectl and the Argo CD / Flux UIs.
 */
export default function CicdLabConsole({
  sessionId, scenario, onExit, onStop, onHints, onCheck, onExtend, hintsLabel, checkDisabled, extendDisabled, embedded = true,
}) {
  const slug = scenario?.slug || ''
  const { state, loading, busy, error, run } = useSimSession(sessionId, slug, cicdApi)
  const [tab, setTab] = useState(null)
  const [labOpen, setLabOpen] = useState(true)

  const view = state?.view
  const tabs = (view?.ui?.tabs || ['code', 'actions']).filter((t) => TABS[t])
  if (view?.delivery?.length) tabs.push('delivery')
  const active = tab && tabs.includes(tab) ? tab : (view?.ui?.default && tabs.includes(view.ui.default) ? view.ui.default : tabs[0])
  const lab = state?.lab || null
  const act = (action, payload, msg) => run(action, payload || {}, msg)
  const Active = TABS[active]?.Panel

  const chromeProps = {
    onHints, onCheck, onExtend, onStop, onBackToTerminal: embedded ? undefined : onExit, hintsLabel, checkDisabled, extendDisabled,
  }

  return (
    <div className={simPanelRoot(embedded, 'bg-[#f6f8fa] text-[#1f2328]')} data-testid="cicd-lab-console">
      <LabChromeBar title={slug.startsWith('gitops') ? 'GitOps Console' : 'CI/CD Console'} subtitle={scenario?.title || slug} accent={ACCENT} {...chromeProps} />
      <div className="flex items-center gap-3 px-4 py-2 bg-[#24292f] text-white text-xs">
        <Cloud size={14} aria-hidden="true" />
        <strong data-testid="repo-name">{view?.repo?.name || 'repository'}</strong>
        <span className="text-slate-400 truncate">{state?.goal?.title || ''}</span>
      </div>
      <nav className="flex gap-1 px-3 pt-2 border-b bg-white overflow-x-auto shrink-0" style={{ borderColor: '#d0d7de' }} aria-label="Repository sections">
        {tabs.map((t) => {
          const Icon = TABS[t].icon
          return (
            <button key={t} type="button" data-testid={`tab-${t}`} aria-current={active === t ? 'page' : undefined} onClick={() => setTab(t)}
              className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium border-b-2 whitespace-nowrap ${active === t ? 'border-[#fd8c73] text-[#1f2328]' : 'border-transparent text-[#656d76] hover:text-[#1f2328]'}`}>
              <Icon size={13} /> {TABS[t].label}
            </button>
          )
        })}
      </nav>
      <div className="flex flex-1 min-h-0">
        <main className="flex-1 min-w-0 overflow-auto p-4" data-testid={`panel-${active}`}>
          {loading && <p className="text-sm text-slate-500">Loading the lab environment…</p>}
          {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
          {view && Active && <Active view={view} act={act} busy={busy} state={state} />}
          {state?.limitations?.length > 0 && (
            <details className="mt-6 text-[11px] text-slate-500 max-w-4xl">
              <summary className="cursor-pointer">About this lab environment</summary>
              <ul className="list-disc pl-5 mt-1 space-y-0.5">{state.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </details>
          )}
        </main>
        {lab && labOpen && (
          <SimLabTasksPanel lab={lab} title={state?.goal?.title || scenario?.title || 'Lab tasks'} accent={ACCENT} testPrefix="cicd"
            border="#d0d7de" ink="#1f2328" onCollapse={() => setLabOpen(false)} />
        )}
        {lab && !labOpen && (
          <button type="button" className="self-start m-2 rounded border border-[#d0d7de] bg-white px-2 py-1 text-xs" onClick={() => setLabOpen(true)} data-testid="cicd-lab-tasks-open">
            Lab tasks {lab.done}/{lab.total}
          </button>
        )}
      </div>
    </div>
  )
}
