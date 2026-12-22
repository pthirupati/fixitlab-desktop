import { useEffect, useState } from 'react'
import { useRunner } from './MonitoringLabWorkbench'
import LabClockBar from './LabClockBar'
import { BrowsePage, DashboardPage, LibraryPanelsPage } from './GrafanaGradedDash'
import GrafanaGradedAlerting from './GrafanaGradedAlerting'
import { AdminPage, ConnectionsPage, ExplorePage, HomePage } from './GrafanaGradedMisc'

/** The Grafana console of a GRADED lab. It is a view onto the lab's Grafana world (`mon_view.grafana`) and every control
 *  edits the same objects the grader reads, through the same JSON-model save the Lab workbench uses. */

export const GRADED_CHILDREN = {
  dashboards: ['Browse', 'Library panels'],
  alerting: ['Alert rules', 'Contact points', 'Notification policies', 'Mute timings'],
  connections: ['Data sources'],
  admin: ['Users', 'Teams'],
}

export default function GrafanaGraded({ state, sessionId, nav = 'dashboards', child, onReload }) {
  const { run, msg, busy } = useRunner(sessionId, onReload)
  const g = state.mon_view?.grafana || {}
  const ev = g.eval || {}
  const [activeDash, setActiveDash] = useState('')
  const childOf = (key) => (GRADED_CHILDREN[key] || []).includes(child) ? child : undefined
  useEffect(() => { if (child === 'Browse') setActiveDash('') }, [child, nav])
  const dash = (g.dashboards || []).find((d) => d.uid === activeDash)
  return (
    <div data-testid="grafana-graded">
      <LabClockBar state={state} sessionId={sessionId} onReload={onReload} />
      {msg && <div className={`mon-banner ${msg.ok ? '' : 'mon-banner-err'}`} role="status" data-testid="graf-message">{msg.text}</div>}
      {nav === 'home' && <HomePage g={g} />}
      {nav === 'dashboards' && childOf('dashboards') === 'Library panels' && <LibraryPanelsPage g={g} ev={ev} run={run} busy={busy} />}
      {nav === 'dashboards' && childOf('dashboards') !== 'Library panels' && (dash
        ? <DashboardPage g={g} ev={ev} dash={dash} run={run} busy={busy} onRefresh={onReload} onBack={() => setActiveDash('')} onPick={setActiveDash} />
        : <BrowsePage g={g} ev={ev} run={run} busy={busy} onOpen={setActiveDash} />)}
      {nav === 'explore' && <ExplorePage g={g} ev={ev} run={run} busy={busy} />}
      {nav === 'alerting' && <GrafanaGradedAlerting g={g} ev={ev} run={run} busy={busy} child={childOf('alerting')} />}
      {nav === 'connections' && <ConnectionsPage g={g} ev={ev} run={run} busy={busy} />}
      {nav === 'admin' && <AdminPage g={g} run={run} busy={busy} child={childOf('admin')} />}
    </div>
  )
}
