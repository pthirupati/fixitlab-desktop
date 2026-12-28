import { useEffect, useMemo, useState } from 'react'
import { GitBranch, Play, Plus, Tag, Undo2 } from 'lucide-react'
import { Btn, Card, Empty, Mono, inputCls } from './ui'
import LabShell from '../../ide/LabShell'
import RepoWorkbench from '../../ide/RepoWorkbench'

/**
 * Repository editor (VS Code style) with the workstation terminal. Editor and terminal share one working copy per branch;
 * a commit that reaches the remote is the only way a change starts workflows or reaches the controllers.
 */
export default function CodePanel({ view, act, busy }) {
  const repo = view.repo
  const branches = Object.keys(repo.branches)
  const sharedBranch = view.cli?.branch || repo.default_branch
  const [branch, setBranch] = useState(sharedBranch)
  const files = useMemo(() => repo.branches[branch]?.files || {}, [repo, branch])
  const changes = view.cli?.changes?.[branch] || {}
  const paths = Object.keys(files).sort()
  const [openPath, setOpenPath] = useState('')
  const [newBranch, setNewBranch] = useState('')
  const [newTag, setNewTag] = useState('')
  const [rendered, setRendered] = useState(null)

  // `git checkout` in the terminal moves the editor with it.
  useEffect(() => { setBranch(sharedBranch) }, [sharedBranch])
  useEffect(() => { if (!branches.includes(branch)) setBranch(repo.default_branch) }, [branches, branch, repo.default_branch])

  const log = repo.branches[branch]?.log || []
  const tags = Object.entries(repo.tags || {})
  const releases = view.releases || []
  const initialPath = paths.find((p) => p.startsWith('.github/workflows/')) || paths[0] || ''

  const pickBranch = (name) => {
    setBranch(name)
    act('checkout_branch', { branch: name })
  }
  // Render (kustomize build / helm template) is offered for the folder of the open file when it holds a kustomization or a chart.
  const renderTarget = (path) => {
    const dir = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : ''
    const parent = dir.split('/').slice(0, -1).join('/')
    const hasIn = (d, name) => paths.includes(d ? `${d}/${name}` : name)
    if (hasIn(dir, 'kustomization.yaml') || hasIn(dir, 'kustomization.yml')) return { kind: 'kustomize_build', dir: dir || '.' }
    if (hasIn(dir, 'Chart.yaml')) return { kind: 'helm_template', dir: dir || '.' }
    if (hasIn(parent, 'Chart.yaml')) return { kind: 'helm_template', dir: parent || '.' }
    return null
  }
  const render = async (target) => {
    const res = await act(target.kind, { branch, path: target.dir, release: 'preview', namespace: 'default' }, null)
    setRendered({ ...target, ok: Boolean(res && res.ok !== false), text: res && res.ok !== false ? res.output || '' : res?.error || 'Render failed' })
  }

  const sidebarTop = (
    <div className="space-y-1 px-2">
      <label className="flex items-center gap-1 text-[11px]"><GitBranch size={12} aria-hidden="true" />
        <select aria-label="Branch" data-testid="branch-select" className="min-w-0 flex-1 rounded border border-[var(--vsc-border)] bg-[var(--vsc-sidebar)] text-[11px]" value={branch}
          onChange={(e) => pickBranch(e.target.value)}>
          {branches.map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
      </label>
      <div className="flex gap-1">
        <input aria-label="New branch name" placeholder="new-branch" value={newBranch} onChange={(e) => setNewBranch(e.target.value)}
          className="min-w-0 flex-1 rounded border border-[var(--vsc-border)] bg-transparent px-1 text-[11px]" />
        <button type="button" className="vsc-btn" disabled={busy || !newBranch.trim()} onClick={async () => {
          const r = await act('create_branch', { name: newBranch.trim(), from: branch }, 'Branch created')
          if (r && r.ok !== false) { pickBranch(newBranch.trim()); setNewBranch('') }
        }}><Plus size={12} /> Branch</button>
      </div>
    </div>
  )

  return (
    <div className="flex flex-col gap-3 min-w-0" data-testid="code-panel">
      <RepoWorkbench
        scope={branch}
        files={files}
        changes={changes}
        busy={busy}
        initialPath={openPath || initialPath}
        sidebarTop={sidebarTop}
        commitLabel={`Commit to ${branch}`}
        onSave={(path, content) => act('write_file', { branch, path, content })}
        onCommit={(path, content, message) => act('save_file', { branch, path, content, message }, 'Committed')}
        onDelete={(path) => act('delete_file', { branch, path, message: `Delete ${path}` }, 'Deleted')}
        toolbarExtra={(path) => {
          const target = renderTarget(path)
          return target && (
            <button type="button" className="vsc-btn" data-testid="render-path" disabled={busy} title={target.kind === 'kustomize_build' ? 'kustomize build' : 'helm template'}
              onClick={() => { setOpenPath(path); render(target) }}><Play size={12} /> Render {target.dir}</button>
          )
        }}
        terminal={<LabShell testPrefix="cicd" prompt={view.cli?.prompt || '$'} intro="Workstation terminal. Type help. It shares the working copy with the editor above."
          run={(command) => act('cli', { command })} />}
      />
      <p className="text-[11px] text-slate-500">Committing to a branch with an open pull request starts its checks; pushes to main start the workflows.</p>
      {rendered && (
        <Card title={`${rendered.kind === 'kustomize_build' ? 'kustomize build' : 'helm template'} ${rendered.dir}`} right={<Btn onClick={() => setRendered(null)}>Close</Btn>}>
          <pre className={`rounded p-2 text-[11px] font-mono overflow-auto max-h-72 ${rendered.ok ? 'bg-slate-50' : 'bg-red-50 text-red-800'}`} data-testid="render-output">{rendered.text}</pre>
        </Card>
      )}
      <div className="grid grid-cols-1 xl:grid-cols-[260px_minmax(0,1fr)] gap-3">
        <Card title={<span className="inline-flex items-center gap-1.5"><Tag size={14} /> Tags and releases</span>}>
          <ul className="text-xs space-y-1" data-testid="tag-list">
            {tags.length === 0 && <li className="text-slate-500">No tags.</li>}
            {tags.map(([name, sha]) => (
              <li key={name} className="flex items-center gap-2"><Mono>{name}</Mono><Mono className="text-slate-500">{String(sha).slice(0, 7)}</Mono>
                {releases.some((r) => r.tag === name) && <span className="rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 px-1.5 text-[10px]">release</span>}
                <button type="button" className="ml-auto text-red-700 hover:underline" data-testid={`delete-tag-${name}`} disabled={busy} onClick={() => act('delete_tag', { name }, 'Tag deleted')}>delete</button></li>
            ))}
          </ul>
          <div className="mt-2 flex gap-1">
            <input aria-label="New tag name" data-testid="new-tag-name" className={inputCls} placeholder="v1.2.3" value={newTag} onChange={(e) => setNewTag(e.target.value)} />
            <Btn testId="create-tag" disabled={busy || !newTag.trim()} onClick={async () => { const r = await act('create_tag', { name: newTag.trim(), branch }, 'Tag created'); if (r && r.ok !== false) setNewTag('') }}>
              <Plus size={12} /> Tag {branch}
            </Btn>
          </div>
          {releases.length > 0 && (
            <ul className="mt-2 text-[11px] text-slate-600 space-y-0.5" data-testid="release-list">
              {releases.map((r) => <li key={r.tag}>Release <Mono>{r.tag}</Mono>{r.assets?.length ? ` with ${r.assets.join(', ')}` : ''}</li>)}
            </ul>
          )}
        </Card>
        <Card title={`Commits on ${branch}`}>
          {log.length === 0 ? <Empty>No commits.</Empty> : (
            <ol className="divide-y text-xs" data-testid="commit-log" style={{ borderColor: '#eaeef2' }}>
              {log.map((c) => (
                <li key={c.sha} className="py-1.5 flex items-center gap-2">
                  <Mono className="text-sky-700">{c.sha}</Mono>
                  <span className="truncate flex-1" title={c.message}>{c.message}</span>
                  <span className="text-slate-500 shrink-0">{c.author}</span>
                  <Btn testId={`revert-${c.sha}`} disabled={busy || !c.parent} title="Create a commit that undoes this one" onClick={() => act('revert_commit', { branch, sha: c.sha }, 'Reverted')}>
                    <Undo2 size={12} /> Revert
                  </Btn>
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>
    </div>
  )
}
