import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { desktopApi, waitForJob, errMsg } from './api'
import { ProgressBar } from './ui'

const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`)
const OPEN = { go: '/playgrounds/go', typescript: '/playgrounds/typescript', postgres: '/playgrounds/postgres', linux: '/real-linux' }

/** Settings > Optional components: parts that are downloaded only on request, with their size, and removable. */
export default function ComponentsSection({ onChanged }) {
  const [list, setList] = useState([])
  const [error, setError] = useState('')
  const alive = useRef(true)
  const followed = useRef(new Set())

  const load = useCallback(() => desktopApi.components()
    .then((d) => { if (alive.current) setList(d.components || []) })
    .catch((e) => { if (alive.current) setError(errMsg(e)) }), [])

  useEffect(() => { alive.current = true; load(); return () => { alive.current = false } }, [load])

  const follow = useCallback(async (id, job) => {
    followed.current.add(job.id)
    const controller = { get aborted() { return !alive.current } }
    try {
      await waitForJob(job.id, (s) => {
        if (alive.current) setList((items) => items.map((c) => (c.id === id ? { ...c, job: s } : c)))
      }, { signal: controller })
    } catch (e) {
      if (alive.current) setError(errMsg(e))
    }
    if (alive.current) { await load(); onChanged?.() }
  }, [load, onChanged])

  // A download started before this page was opened.
  useEffect(() => {
    list.forEach((c) => {
      if (c.job?.state === 'running' && !followed.current.has(c.job.id)) follow(c.id, c.job)
    })
  }, [list, follow])

  const act = async (work) => {
    setError('')
    try { await work() } catch (e) { setError(errMsg(e)) }
  }
  const install = (c) => act(async () => follow(c.id, await desktopApi.installComponent(c.id)))
  const remove = (c) => act(async () => {
    if (!window.confirm(`Remove ${c.name}?\n\nNothing you installed yourself is affected.`)) return
    const result = await desktopApi.removeFromAllDownloads([`component:${c.id}`])
    if (result.failed?.length) setError(result.failed[0].error)
    await load()
    onChanged?.()
  })

  return (
    <section className="glass-card rounded-2xl p-5 mb-5 space-y-3" aria-labelledby="components-title">
      <h2 id="components-title" className="text-lg font-semibold m-0 text-white">Optional components</h2>
      <p className="text-sm text-surface-400 m-0">
        Not part of the installed app. Each is free, needs no account or key, is checked against a fixed checksum,
        continues where it stopped if interrupted, and can be removed at any time.
      </p>
      <ul className="space-y-3 m-0 p-0 list-none">
        {list.map((c) => {
          const running = c.job?.state === 'running'
          return (
            <li key={c.id} className="border border-surface-800 rounded-xl p-3 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-white font-medium">{c.name} {c.version}</span>
                <span className="text-xs text-surface-400">
                  {c.installed ? `Installed, ${size(c.disk_bytes)} on disk` : `Download ${size(c.download_bytes)}, about ${size(c.unpacked_bytes)} on disk`}
                </span>
                <span className="ml-auto flex gap-2">
                  {c.installed && <Link className="btn-secondary text-sm" to={OPEN[c.id]}>Open</Link>}
                  {c.installed && <button type="button" className="btn-secondary text-sm" onClick={() => remove(c)}>Remove</button>}
                  {!c.installed && !running && !c.unsupported && (
                    <button type="button" className="btn-primary text-sm" onClick={() => install(c)}>
                      {c.downloaded_bytes ? `Resume download of ${c.name}` : `Download ${c.name}`}
                    </button>
                  )}
                  {running && <button type="button" className="btn-secondary text-sm" onClick={() => act(() => desktopApi.cancelJob(c.job.id))}>Cancel</button>}
                </span>
              </div>
              <p className="text-xs text-surface-400 m-0">{c.summary} Licence: {c.licence}.</p>
              {c.unsupported && <p className="text-xs text-amber-300 m-0">Not available on this computer. {c.unsupported}</p>}
              {running && <ProgressBar percent={c.job.percent} label={c.job.message} />}
              {c.job?.state === 'error' && <p className="text-xs text-amber-300 m-0">{c.job.error}</p>}
            </li>
          )
        })}
      </ul>
      {error && <p role="alert" className="text-sm text-amber-300 m-0">{error}</p>}
    </section>
  )
}
