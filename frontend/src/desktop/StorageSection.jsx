import { useEffect, useState } from 'react'
import { desktopApi, errMsg } from './api'

const size = (bytes) => {
  if (!bytes) return ''
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`
  return bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`
}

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

  const [usage, setUsage] = useState(null)
  const [picked, setPicked] = useState({})

  useEffect(() => {
    let alive = true
    desktopApi.storage()
      .then((u) => { if (alive) setUsage(u) })
      .catch((e) => { if (alive) setError(errMsg(e)) })
    return () => { alive = false }
  }, [])

  const chosen = (usage?.history || []).filter((h) => picked[h.id] && h.count)
  const clear = async () => {
    const list = chosen.map((h) => `- ${h.label}. ${h.keeps}`).join('\n')
    if (!window.confirm(`Clear this history? It cannot be undone.\n\n${list}`)) return
    setBusy('clear')
    setError('')
    try {
      setUsage(await desktopApi.clearHistory(chosen.map((h) => h.id)))
      setPicked({})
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
      {usage && (
        <div className="space-y-2">
          <p className="text-sm text-surface-300 m-0">FixItLab is using {size(usage.total) || '0 KB'} in its data folder.</p>
          <table className="w-full text-xs">
            <caption className="sr-only">Disk space by kind</caption>
            <tbody>
              {usage.parts.map((p) => (
                <tr key={p.id}>
                  <th scope="row" className="text-left font-normal text-surface-400 py-0.5">{p.label}</th>
                  <td className="text-right text-surface-300 whitespace-nowrap">{size(p.bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <fieldset className="border-0 p-0 m-0 space-y-1">
            <legend className="text-sm text-surface-200 mb-1">Clear history</legend>
            {usage.history.map((h) => (
              <label key={h.id} className="flex items-start gap-2 text-xs text-surface-400">
                <input type="checkbox" checked={!!picked[h.id] && !!h.count} disabled={!h.count || !!busy}
                  onChange={(e) => setPicked((c) => ({ ...c, [h.id]: e.target.checked }))} />
                <span>{h.label} <span className="text-surface-500">{h.count ? `(${h.count}${h.bytes ? `, ${size(h.bytes)}` : ''})` : '(none)'}</span></span>
              </label>
            ))}
            <button type="button" className="btn-secondary text-sm mt-1" disabled={!chosen.length || !!busy} onClick={clear}>
              {busy === 'clear' ? 'Clearing…' : 'Clear selected'}
            </button>
          </fieldset>
        </div>
      )}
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
