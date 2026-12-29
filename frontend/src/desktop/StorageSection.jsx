import { useEffect, useState } from 'react'
import { desktopApi, errMsg } from './api'

const size = (bytes) => (!bytes ? '' : bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`)

/**
 * Settings > Disk space: everything FixItLab downloaded after it was installed (models, voices, content packs,
 * installers), what stays if each is removed, and what is never removed. Each removal asks first.
 */
export default function StorageSection({ onRemoved }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    desktopApi.allDownloads()
      .then((d) => { if (alive) setData(d) })
      .catch((e) => { if (alive) setError(errMsg(e)) })
    return () => { alive = false }
  }, [])

  const remove = async (item) => {
    if (!window.confirm(`Remove ${item.label}?\n\n${item.stays}`)) return
    setBusy(item.id)
    setError('')
    try {
      const result = await desktopApi.removeFromAllDownloads([item.id])
      setData((d) => ({ ...d, items: result.items || [] }))
      if (result.failed?.length) setError(result.failed[0].error)
      else onRemoved?.()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy('')
    }
  }

  const items = data?.items || []
  return (
    <section className="glass-card rounded-2xl p-5 mb-5 space-y-3" aria-labelledby="storage-title">
      <h2 id="storage-title" className="text-lg font-semibold m-0 text-white">Disk space</h2>
      {data && !items.length && <p className="text-sm text-surface-400 m-0">Nothing has been downloaded that can be removed.</p>}
      <ul className="m-0 p-0 list-none space-y-3">
        {items.map((i) => (
          <li key={i.id} className="flex items-start gap-3 text-sm">
            <div className="flex-1 min-w-0">
              <div className="text-surface-200 break-all">{i.label} <span className="text-surface-500">{size(i.bytes)}</span></div>
              <div className="text-xs text-surface-500">{i.stays}</div>
            </div>
            <button type="button" className="btn-secondary text-sm" disabled={!!busy} onClick={() => remove(i)}
              aria-label={`Remove ${i.label}`}>
              {busy === i.id ? 'Removing…' : 'Remove'}
            </button>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-amber-300 text-sm m-0">{error}</p>}
      {data?.kept && <p className="text-xs text-surface-500 m-0">Never removed here: {data.kept.join('; ')}.</p>}
    </section>
  )
}
