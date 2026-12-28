import { useState } from 'react'
import { k8sApi } from '../../api/k8s'
import LabWorkspaceEditor from '../ide/LabWorkspaceEditor'
import { K8sKubectlTerminal, KINDS } from './K8sWorkbench'

/** VS Code style editor over the lab cluster's manifest files, with kubectl underneath. */
export default function K8sCodeEditor({
  sessionId, files, namespace = 'default', refresh, showTerminal = true, manageFiles = false, version,
}) {
  const [kind, setKind] = useState('Deployment')
  const [name, setName] = useState('')

  const openLive = async ({ openBuffer, report }) => {
    const object = name.trim()
    if (!object) return
    try {
      const res = await k8sApi.getManifest(sessionId, kind, object, namespace)
      if (res?.ok === false || !res?.text) report(res?.error || res?.message || `${kind} ${object} was not found`)
      else openBuffer(`${kind.toLowerCase()}-${object}.yaml`, res.text)
    } catch (e) {
      report(e?.response?.data?.error || 'Could not read the object')
    }
  }

  return (
    <LabWorkspaceEditor
      testPrefix="k8s-code"
      rootLabel="/home/lab"
      height="100%"
      draftKey={`k8s:${sessionId}`}
      paths={files}
      load={(path) => k8sApi.readManifest(sessionId, path)}
      save={async (path, text) => {
        const res = await k8sApi.saveManifest(sessionId, path, text)
        if (res?.ok !== false) await refresh?.()
        return res
      }}
      version={version}
      canApply={manageFiles ? (path) => /\.(ya?ml|json)$/i.test(path) : undefined}
      remove={manageFiles ? async (path) => {
        const res = await k8sApi.deleteFile(sessionId, path)
        await refresh?.()
        return res
      } : undefined}
      rename={manageFiles ? async (path, next) => {
        const res = await k8sApi.renameFile(sessionId, path, next)
        await refresh?.()
        return res
      } : undefined}
      apply={async (_path, text) => {
        const res = await k8sApi.applyManifest(sessionId, text, namespace)
        await refresh?.()
        return res
      }}
      terminal={showTerminal ? <K8sKubectlTerminal sessionId={sessionId} onAfter={refresh} /> : null}
      renderToolbarExtra={(editor) => (
        <span className="flex items-center gap-1">
          <select aria-label="Live object kind" value={kind} onChange={(e) => setKind(e.target.value)}
            className="rounded border border-slate-600 bg-slate-800 text-slate-100 text-[11px] py-1">
            {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
          <input aria-label="Live object name" value={name} onChange={(e) => setName(e.target.value)} placeholder="object name"
            onKeyDown={(e) => { if (e.key === 'Enter') openLive(editor) }}
            className="w-28 rounded border border-slate-600 bg-transparent px-1.5 py-1 text-[11px] text-slate-100" />
          <button type="button" disabled={!name.trim()} onClick={() => openLive(editor)}
            className="px-2 py-1 rounded text-[11px] border border-slate-600 text-slate-200 hover:border-sky-400 disabled:opacity-40">
            Open YAML
          </button>
        </span>
      )}
    />
  )
}
