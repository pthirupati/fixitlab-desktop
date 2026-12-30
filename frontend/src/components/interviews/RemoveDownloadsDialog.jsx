import { useModalA11y } from '../ConfirmModal'
import { useCallback, useEffect, useState } from 'react'
import { desktopApi, errMsg } from '../../desktop/api'

const size = (bytes) => (!bytes ? '' : bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`)

/**
 * Offers to delete what FixItLab downloaded for interviews (the engine lists only that).
 * After an interview it appears once per round, unless switched off; `manual` is the Settings button.
 */
export default function RemoveDownloadsDialog({ onceKey = '', manual = false, onClose }) {
  const [items, setItems] = useState(null)
  const [picked, setPicked] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [closed, setClosed] = useState(false)
  const seenKey = `fixitlab.removeOffer.${onceKey}`

  // useCallback with stable setters: the loading effect and a failed removal share it.
  const show = useCallback((list) => {
    setItems(list)
    setPicked(Object.fromEntries(list.map((i) => [i.id, true])))
  }, [])

  useEffect(() => {
    let alive = true
    if (!manual && sessionStorage.getItem(seenKey)) return undefined
    desktopApi.downloads()
      .then((data) => { if (alive && (manual || data.ask)) show(data.items || []) })
      .catch((e) => { if (alive && manual) { setError(errMsg(e)); setItems([]) } })
    return () => { alive = false }
  }, [manual, seenKey, show])

  const close = () => {
    if (!manual) sessionStorage.setItem(seenKey, '1')
    setClosed(true)
    onClose?.()
  }

  const stopAsking = async () => {
    try { await desktopApi.saveSetup({ offer_model_removal: false }) } catch { /* it asks again next time */ }
    close()
  }

  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await desktopApi.removeDownloads(items.filter((i) => picked[i.id]).map((i) => i.id))
      if (!result.failed?.length) close()
      else {
        show(result.items || [])
        setError(result.failed[0].error)
      }
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  const shown = !closed && !!items && (manual || items.length > 0)
  const dialogRef = useModalA11y(shown, () => { if (!busy) close() })
  if (!shown) return null
  const chosen = items.filter((i) => picked[i.id])
  const total = chosen.reduce((sum, i) => sum + (i.bytes || 0), 0)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="remove-downloads-title"
        className="w-full max-w-md rounded-2xl border border-surface-700 bg-surface-900 p-5 space-y-3 text-sm text-surface-300">
        <h2 id="remove-downloads-title" className="text-base font-semibold text-white m-0">Free up disk space?</h2>
        {items.length ? (
          <>
            <p className="m-0">
              FixItLab downloaded these for interviews. Removing them means downloading again before you next need them.
              Models you had before are not listed and stay.
            </p>
            <ul className="space-y-1 m-0 p-0 list-none">
              {items.map((i) => (
                <li key={i.id}>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={!!picked[i.id]} disabled={busy}
                      onChange={(e) => setPicked((p) => ({ ...p, [i.id]: e.target.checked }))} />
                    <span className="flex-1">{i.label}</span>
                    <span className="text-surface-500">{size(i.bytes)}</span>
                  </label>
                </li>
              ))}
            </ul>
          </>
        ) : <p className="m-0">There is nothing downloaded by FixItLab to remove.</p>}
        {error && <p role="alert" className="text-amber-300 m-0">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          {!manual && (
            <button type="button" className="text-xs text-surface-500 underline mr-auto" disabled={busy} onClick={stopAsking}>
              Don&apos;t ask again
            </button>
          )}
          <button type="button" className="btn-secondary text-sm" disabled={busy} onClick={close}>
            {items.length ? 'Keep them' : 'Close'}
          </button>
          {items.length > 0 && (
            <button type="button" className="btn-primary text-sm" disabled={busy || !chosen.length} onClick={remove}>
              {busy ? 'Removing…' : `Remove${total ? ` (${size(total)})` : ''}`}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
