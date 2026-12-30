import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search } from 'lucide-react'
import api from '../../api/client'
import { useModalA11y } from '../../components/ConfirmModal'
import { filterItems, loadPaletteItems } from './paletteItems'
import { leaveThen } from './leaveGuard'
import { mouseOnly } from '../../utils/a11y'

export default function CommandPalette({ onClose }) {
  const navigate = useNavigate()
  const panel = useModalA11y(true, onClose)
  const [query, setQuery] = useState('')
  const [items, setItems] = useState([])
  const [labs, setLabs] = useState([])
  const [selected, setSelected] = useState(0)

  useEffect(() => {
    let alive = true
    loadPaletteItems().then((list) => { if (alive) setItems(list) })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    setSelected(0)
    setLabs([])
    if (query.trim().length < 2) return undefined
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.get(`/search/?q=${encodeURIComponent(query.trim())}`, { signal: controller.signal, silentError: true })
        .then((res) => setLabs((res.data?.results ?? []).map((s) => ({ kind: 'Lab', title: s.title, to: `/scenarios/${s.slug}` }))))
        .catch(() => {})
    }, 200)
    return () => { clearTimeout(timer); controller.abort() }
  }, [query])

  const results = [...filterItems(items, query), ...labs]
  const current = Math.min(selected, Math.max(results.length - 1, 0))

  useEffect(() => {
    document.getElementById(`palette-option-${current}`)?.scrollIntoView?.({ block: 'nearest' })
  }, [current])

  const open = (item) => {
    if (!item) return
    onClose()
    leaveThen(() => navigate(item.to))
  }

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (results.length) setSelected((current + (e.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length)
    }
    if (e.key === 'Enter') { e.preventDefault(); open(results[current]) }
  }

  return (
    <div className="fixed inset-0 z-[110] flex justify-center items-start pt-[12vh] px-4 bg-black/60" onMouseDown={onClose}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label="Command palette"
        className="w-full max-w-xl rounded-2xl border border-surface-700 bg-surface-900 shadow-2xl overflow-hidden"
        onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 px-4 border-b border-surface-800">
          <Search size={16} className="text-surface-500" aria-hidden="true" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={results.length ? `palette-option-${current}` : undefined}
            aria-label="Search pages, labs, tutorials and settings"
            placeholder="Search pages, labs, tutorials and settings"
            className="flex-1 bg-transparent py-3.5 text-sm text-surface-100 outline-none"
          />
        </div>
        <div id="palette-list" role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto py-1">
          {results.map((item, i) => (
            <div key={`${item.kind}:${item.to}:${item.title}`} id={`palette-option-${i}`} role="option" aria-selected={i === current}
              onMouseMove={() => setSelected(i)} {...mouseOnly(() => open(item))}
              className={`flex justify-between gap-3 px-4 py-2 text-sm cursor-pointer ${i === current ? 'bg-surface-800 text-white' : 'text-surface-300'}`}>
              <span className="truncate">{item.title}</span>
              <span className="text-xs text-surface-500 shrink-0">{item.kind}</span>
            </div>
          ))}
        </div>
        {!results.length && <p role="status" className="px-4 py-4 text-sm text-surface-500">Nothing matches.</p>}
      </div>
    </div>
  )
}
