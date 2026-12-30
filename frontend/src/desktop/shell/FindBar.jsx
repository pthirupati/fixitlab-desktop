import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronUp, X } from 'lucide-react'
import { clearMatches, findRanges, showMatches } from './find'

export default function FindBar({ onClose, pathname }) {
  const [query, setQuery] = useState('')
  const [matches, setMatches] = useState([])
  const [index, setIndex] = useState(0)
  const input = useRef(null)

  useEffect(() => {
    input.current?.focus()
    return clearMatches
  }, [])

  const search = useCallback((text) => {
    clearMatches()
    const found = findRanges(document.getElementById('main-content') || document.body, text)
    setMatches(found)
    setIndex(0)
    if (found.length) showMatches(found, 0)
  }, [])

  useEffect(() => { search(query) }, [query, pathname, search])

  const step = (by) => {
    if (!matches.length) return
    const next = (index + by + matches.length) % matches.length
    setIndex(next)
    showMatches(matches, next)
  }

  return (
    <div role="search" aria-label="Find on this page"
      className="fixed top-3 right-4 z-[120] flex items-center gap-1.5 rounded-xl border border-surface-700 bg-surface-900 px-2 py-1.5 shadow-2xl">
      <style>{'::highlight(fixitlab-find){background:#fde68a;color:#111}::highlight(fixitlab-find-current){background:#fb923c;color:#111}'}</style>
      <input
        ref={input}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') onClose()
          if (e.key === 'Enter') step(e.shiftKey ? -1 : 1)
        }}
        aria-label="Find on this page"
        placeholder="Find on this page"
        className="bg-transparent text-sm text-surface-100 outline-none w-48"
      />
      <span role="status" className="text-xs text-surface-500 min-w-[52px] text-right">
        {query ? (matches.length ? `${index + 1} of ${matches.length}` : 'No match') : ''}
      </span>
      <button type="button" aria-label="Previous match" onClick={() => step(-1)} className="p-1 text-surface-400 hover:text-white"><ChevronUp size={14} /></button>
      <button type="button" aria-label="Next match" onClick={() => step(1)} className="p-1 text-surface-400 hover:text-white"><ChevronDown size={14} /></button>
      <button type="button" aria-label="Close find" onClick={onClose} className="p-1 text-surface-400 hover:text-white"><X size={14} /></button>
    </div>
  )
}
