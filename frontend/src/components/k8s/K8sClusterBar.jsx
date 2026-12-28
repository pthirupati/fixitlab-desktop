import { useState } from 'react'
import { k8sApi, WORKSPACE_ID } from '../../api/k8s'
import { SimModal } from '../sim/shared'

const ghost = 'k8s-btn-ghost'
const CONFIRM = {
  delete_cluster: (name) => `Delete cluster ${name} and everything deployed in it? Your project files and pushed images are kept.`,
  reset_cluster: (name) => `Reset cluster ${name} to empty? Your project files and pushed images are kept.`,
  reset: () => 'Reset the whole workspace? All clusters, images and your edits to project files are removed and the starter files come back.',
}

/** Which of the learner's clusters is current, and the operations on them. */
export default function K8sClusterBar({ workspace, busy, run }) {
  const [creating, setCreating] = useState(false)
  const [confirming, setConfirming] = useState('')
  const [name, setName] = useState('')
  const [version, setVersion] = useState(workspace.default_version)
  const [profile, setProfile] = useState(workspace.profiles[0]?.id || 'standard')
  const { current, clusters } = workspace
  const act = (action, payload, message) => run(() => k8sApi.action(WORKSPACE_ID, action, payload), message)
  const full = clusters.length >= workspace.max_clusters

  return (
    <div className="shrink-0 flex flex-wrap items-center gap-2 px-3 py-1.5 bg-white border-b border-slate-200 text-xs text-slate-700" data-testid="k8s-cluster-bar">
      <span className="rounded bg-amber-100 text-amber-900 px-2 py-0.5 font-semibold">Simulated cluster</span>
      <label className="flex items-center gap-1">Context
        <select aria-label="Cluster" className="border rounded px-1 py-0.5 bg-white" value={current} disabled={busy}
          onChange={(e) => act('use_cluster', { name: e.target.value }, 'Switched cluster')}>
          {clusters.map((c) => <option key={c.name} value={c.name}>{`${c.name} (${c.version}, ${c.nodes} nodes)`}</option>)}
        </select>
      </label>
      <button type="button" className={ghost} disabled={busy || full} title={full ? `You can keep ${workspace.max_clusters} clusters` : undefined}
        onClick={() => setCreating(true)}>New cluster</button>
      <button type="button" className={ghost} disabled={busy || clusters.length < 2} onClick={() => setConfirming('delete_cluster')}>Delete cluster</button>
      <button type="button" className={ghost} disabled={busy} onClick={() => setConfirming('reset_cluster')}>Reset cluster</button>
      <button type="button" className={ghost} disabled={busy} onClick={() => setConfirming('reset')}>Reset workspace</button>
      {workspace.starters.map((starter) => (
        <button key={starter} type="button" className={ghost} disabled={busy} title="Add the starter files you do not already have"
          onClick={() => act('add_starter', { name: starter }, 'Starter files added')}>{`Restore ${starter} files`}</button>
      ))}

      <SimModal open={creating} onClose={() => setCreating(false)} title="New cluster"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setCreating(false)}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy || !name.trim()}
            onClick={() => {
              act('create_cluster', { name: name.trim(), version, profile }, 'Cluster created')
              setCreating(false)
              setName('')
            }}>Create</button>
        </>}>
        <div className="space-y-3 text-sm text-slate-200">
          <label className="block">Name
            <input aria-label="Cluster name" className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900" value={name}
              onChange={(e) => setName(e.target.value)} placeholder="staging" />
          </label>
          <label className="block">Kubernetes version
            <select aria-label="Kubernetes version" className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900" value={version} onChange={(e) => setVersion(e.target.value)}>
              {workspace.versions.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </label>
          <label className="block">Size
            <select aria-label="Cluster size" className="mt-1 w-full border rounded px-2 py-1.5 text-slate-900" value={profile} onChange={(e) => setProfile(e.target.value)}>
              {workspace.profiles.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </label>
          <p className="text-xs text-slate-400">GPU sizes are simulated: no real GPU, readings are modelled. Release list checked on {workspace.versions_checked_on}.</p>
        </div>
      </SimModal>

      <SimModal open={!!confirming} onClose={() => setConfirming('')} title="Please confirm"
        footer={<>
          <button type="button" className="text-sm px-3 text-slate-300" onClick={() => setConfirming('')}>Cancel</button>
          <button type="button" className="k8s-btn-primary px-3 py-1.5 text-sm" disabled={busy} data-testid="k8s-cluster-confirm"
            onClick={() => {
              act(confirming, { name: current }, 'Done')
              setConfirming('')
            }}>Confirm</button>
        </>}>
        <p className="text-sm text-slate-200">{confirming ? CONFIRM[confirming](current) : ''}</p>
      </SimModal>
    </div>
  )
}
