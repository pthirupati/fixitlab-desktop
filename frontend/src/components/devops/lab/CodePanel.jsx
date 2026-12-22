import { useEffect, useMemo, useState } from 'react'
import { FileText, GitBranch, GitCommit, Play, Plus, Tag, Trash2, Undo2 } from 'lucide-react'
import { Btn, Card, Empty, Mono, areaCls, inputCls } from './ui'

/** Repository browser and editor. A commit is the only way a file changes; pushes start the workflows. */
export default function CodePanel({ view, act, busy }) {
  const repo = view.repo
  const branches = Object.keys(repo.branches)
  const [branch, setBranch] = useState(repo.default_branch)
  const files = useMemo(() => repo.branches[branch]?.files || {}, [repo, branch])
  const paths = useMemo(() => Object.keys(files).sort(), [files])
  const [path, setPath] = useState(() => paths.find((p) => p.startsWith('.github/workflows/')) || paths[0] || '')
  const [drafts, setDrafts] = useState({})
  const [message, setMessage] = useState('')
  const [newPath, setNewPath] = useState('')
  const [newBranch, setNewBranch] = useState('')
  const [newTag, setNewTag] = useState('')
  const [rendered, setRendered] = useState(null)

  useEffect(() => { if (!branches.includes(branch)) setBranch(repo.default_branch) }, [branches, branch, repo.default_branch])
  useEffect(() => { if (path && !(path in files) && !(path in drafts)) setPath(paths[0] || '') }, [files, paths, path, drafts])

  const saved = files[path]
  const draft = path in drafts ? drafts[path] : (saved ?? '')
  const dirty = path in drafts && drafts[path] !== (saved ?? '')
  const log = repo.branches[branch]?.log || []

  const commit = async () => {
    const res = await act('save_file', { branch, path, content: draft, message }, 'Committed')
    if (res && res.ok !== false) {
      setDrafts((d) => { const n = { ...d }; delete n[path]; return n })
      setMessage('')
    }
  }
  const addFile = () => {
    const p = newPath.trim().replace(/^\/+/, '')
    if (!p) return
    setDrafts((d) => ({ ...d, [p]: '' }))
    setPath(p)
    setNewPath('')
  }
  const tree = [...new Set([...paths, ...Object.keys(drafts).filter((p) => !(p in files))])].sort()
  const tags = Object.entries(repo.tags || {})
  const releases = view.releases || []
  // Render (kustomize build / helm template) is offered for the folder of the open file when it holds a kustomization or a chart.
  const dir = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : ''
  const hasIn = (name) => paths.includes(dir ? `${dir}/${name}` : name)
  const renderKind = hasIn('kustomization.yaml') || hasIn('kustomization.yml') ? 'kustomize_build' : (hasIn('Chart.yaml') || paths.some((q) => q === `${dir ? dir.split('/').slice(0, -1).join('/') + '/' : ''}Chart.yaml`)) ? 'helm_template' : ''
  const renderDir = renderKind === 'helm_template' && !hasIn('Chart.yaml') ? dir.split('/').slice(0, -1).join('/') : dir
  const render = async () => {
    const res = await act(renderKind, { branch, path: renderDir || '.', release: 'preview', namespace: 'default' }, null)
    setRendered(res && res.ok !== false ? { ok: true, text: res.output || '' } : { ok: false, text: res?.error || 'Render failed' })
  }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[260px_minmax(0,1fr)] gap-3 h-full min-h-0" data-testid="code-panel">
      <div className="flex flex-col gap-3 min-h-0">
        <Card title={<span className="inline-flex items-center gap-1.5"><GitBranch size={14} /> Branch</span>}>
          <select aria-label="Branch" data-testid="branch-select" className={inputCls} value={branch} onChange={(e) => { setBranch(e.target.value); setDrafts({}) }}>
            {branches.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
          <div className="mt-2 flex gap-1">
            <input aria-label="New branch name" className={inputCls} placeholder="new-branch" value={newBranch} onChange={(e) => setNewBranch(e.target.value)} />
            <Btn disabled={busy || !newBranch.trim()} onClick={async () => { const r = await act('create_branch', { name: newBranch.trim(), from: branch }, 'Branch created'); if (r && r.ok !== false) { setBranch(newBranch.trim()); setNewBranch('') } }}>
              <Plus size={12} /> Branch
            </Btn>
          </div>
        </Card>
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
        <Card title="Files" className="flex-1 min-h-0 overflow-auto">
          <ul className="space-y-0.5" data-testid="file-tree">
            {tree.map((p) => (
              <li key={p}>
                <button type="button" data-testid={`file-${p}`} onClick={() => setPath(p)}
                  className={`w-full text-left rounded px-2 py-1 text-xs flex items-center gap-1.5 ${p === path ? 'bg-sky-50 text-sky-900 font-semibold' : 'hover:bg-slate-50'}`}>
                  <FileText size={12} className="shrink-0 text-slate-400" />
                  <span className="truncate">{p}</span>
                  {p in drafts && drafts[p] !== (files[p] ?? '') && <span className="ml-auto text-amber-600" aria-label="unsaved changes">●</span>}
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-2 flex gap-1">
            <input aria-label="New file path" className={inputCls} placeholder="dir/file.yaml" value={newPath} onChange={(e) => setNewPath(e.target.value)} />
            <Btn onClick={addFile} disabled={!newPath.trim()}><Plus size={12} /> File</Btn>
          </div>
        </Card>
      </div>

      <div className="flex flex-col gap-3 min-h-0 min-w-0">
        <Card title={<Mono>{path || 'No file selected'}</Mono>} className="flex-1 min-h-[260px] flex flex-col"
          right={path && (path in files) ? (
            <span className="flex gap-1">
              {renderKind && <Btn testId="render-path" disabled={busy} title={renderKind === 'kustomize_build' ? 'kustomize build' : 'helm template'} onClick={render}><Play size={12} /> Render {renderDir || '.'}</Btn>}
              <Btn tone="danger" disabled={busy} onClick={() => act('delete_file', { branch, path, message: `Delete ${path}` }, 'Deleted')}><Trash2 size={12} /> Delete file</Btn>
            </span>
          ) : null}>
          {path ? (
            <>
              <textarea aria-label={`Contents of ${path}`} data-testid="code-editor" spellCheck={false} className={`${areaCls} flex-1 min-h-[240px] h-[320px]`}
                value={draft} onChange={(e) => setDrafts((d) => ({ ...d, [path]: e.target.value }))} />
              <div className="mt-2 flex flex-wrap gap-2 items-center">
                <input aria-label="Commit message" className={`${inputCls} max-w-md`} placeholder={`Update ${path}`} value={message} onChange={(e) => setMessage(e.target.value)} />
                <Btn tone="primary" testId="commit-file" disabled={busy || (!dirty && path in files)} onClick={commit}><GitCommit size={12} /> Commit to {branch}</Btn>
                {dirty && <Btn onClick={() => setDrafts((d) => { const n = { ...d }; delete n[path]; return n })}>Discard changes</Btn>}
              </div>
              <p className="mt-1 text-[11px] text-slate-500">Committing to a branch with an open pull request starts its checks; pushes to main start the workflows.</p>
            </>
          ) : <Empty>Select a file.</Empty>}
        </Card>
        {rendered && (
          <Card title={`${renderKind === 'kustomize_build' ? 'kustomize build' : 'helm template'} ${renderDir || '.'}`} right={<Btn onClick={() => setRendered(null)}>Close</Btn>}>
            <pre className={`rounded p-2 text-[11px] font-mono overflow-auto max-h-72 ${rendered.ok ? 'bg-slate-50' : 'bg-red-50 text-red-800'}`} data-testid="render-output">{rendered.text}</pre>
          </Card>
        )}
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
