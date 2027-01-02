import { useEffect, useState } from 'react'
import { scenarioApi } from '../../api/scenarios'
import { Link } from 'react-router-dom'
import { CheckCircle2, ChevronRight, Search } from 'lucide-react'
import Pagination from '../Pagination'
import { PracticeBadge, PRACTICE_NOTE, CommandPracticeBadge } from '../practice/PracticeLab'

const PAGE_SIZE = 50
const SEARCH_DELAY_MS = 250

/** Every lab of one technology, scored first, then practice: filtered and paged by the server, nothing cut off. */
export default function TechLabList({ slug, track = '', category, onCategoryChange }) {
  const [scoring, setScoring] = useState('all')
  const [more, setMore] = useState(false)
  const [difficulty, setDifficulty] = useState('')
  const [search, setSearch] = useState('')
  const [needle, setNeedle] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  // A topic or learning track picked elsewhere on the page starts from its first result.
  const [shown, setShown] = useState(`${category}|${track}`)
  if (`${category}|${track}` !== shown) {
    setShown(`${category}|${track}`)
    setPage(1)
  }

  useEffect(() => {
    const timer = setTimeout(() => { setNeedle(search.trim()); setPage(1) }, needle === search.trim() ? 0 : SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [search]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const request = new AbortController()
    setFailed(false)
    scenarioApi.getTechnologyLabs(slug, {
      page, page_size: PAGE_SIZE, q: needle, difficulty, category, track, scoring: scoring === 'all' ? '' : scoring,
      core: more || track || scoring !== 'all' ? '' : '1',
    }, { signal: request.signal })
      .then((next) => { if (!request.signal.aborted) setData(next) })
      .catch(() => { if (!request.signal.aborted) setFailed(true) })
    return () => request.abort()
  }, [slug, page, needle, difficulty, category, track, scoring, more, attempt])

  const rows = data?.results || []
  const totals = data?.totals || { all: 0, scored: 0, practice: 0 }
  const categories = data?.categories || []
  const count = data?.count || 0
  const current = data?.page || 1
  const totalPages = Math.max(1, Math.ceil(count / (data?.page_size || PAGE_SIZE)))
  const first = (current - 1) * (data?.page_size || PAGE_SIZE)

  const reset = (setter) => (value) => { setter(value); setPage(1) }
  const goTo = (next) => {
    setPage(next)
    document.getElementById('tech-lab-list')?.scrollIntoView?.({ block: 'start' })
  }

  return (
    <div id="tech-lab-list" className="scroll-mt-4">
      <div className="flex items-center justify-between gap-2 mb-3 flex-wrap">
        <h3 className="font-display font-bold text-base text-white m-0">All labs</h3>
        <div className="flex gap-2 flex-wrap" role="group" aria-label="Scoring">
          {[['all', 'All', totals.all], ['scored', 'Scored', totals.scored], ['practice', 'Practice', totals.practice]].map(([value, label, total]) => (
            <button
              key={value}
              type="button"
              aria-pressed={scoring === value}
              onClick={() => reset(setScoring)(value)}
              className={`text-xs px-3 py-1.5 rounded-full border ${scoring === value ? 'border-accent-cyan text-accent-cyan bg-accent-cyan/10' : 'border-white/10 text-surface-400 hover:text-white'}`}
            >
              {label} ({total})
            </button>
          ))}
        </div>
      </div>

      <div className="flex gap-2 flex-wrap mb-2">
        <div className="relative flex-1 min-w-[180px]">
          <Search size={14} aria-hidden="true" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-surface-500 pointer-events-none" />
          <input type="search" aria-label="Search these labs" placeholder="Search these labs…" value={search}
            onChange={(e) => setSearch(e.target.value)} className="input-field pl-8 py-1.5 text-sm w-full" />
        </div>
        <select aria-label="Difficulty" value={difficulty} onChange={(e) => reset(setDifficulty)(e.target.value)} className="input-field py-1.5 text-sm w-auto">
          <option value="">Any difficulty</option>
          {(data?.difficulties || []).map((d) => (
            <option key={d} value={d}>{d[0].toUpperCase() + d.slice(1)}</option>
          ))}
        </select>
        <select aria-label="Topic" value={category} onChange={(e) => reset(onCategoryChange)(e.target.value)} className="input-field py-1.5 text-sm w-auto max-w-[240px]">
          <option value="">All topics</option>
          {category && !categories.includes(category) && <option value={category}>{category}</option>}
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>

      <p role="status" className="text-2xs text-surface-400 m-0 mb-1">
        {!data ? (failed ? '' : 'Loading labs…')
          : count === 0 ? 'No labs match these filters.' : `Showing ${first + 1}–${first + rows.length} of ${count} labs`}
      </p>
      {(more || data?.more_count > 0) && (
        <button type="button" aria-pressed={more} onClick={() => reset(setMore)(!more)}
          className={`text-xs px-3 py-1.5 rounded-full border mb-2 ${more ? 'border-accent-cyan text-accent-cyan bg-accent-cyan/10' : 'border-white/10 text-surface-400 hover:text-white'}`}>
          More practice{!more && ` (+${data.more_count})`}
        </button>
      )}
      {failed && (
        <p role="alert" className="text-xs text-amber-300 m-0 mb-2">
          The labs could not be loaded.{' '}
          <button type="button" className="underline" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
        </p>
      )}
      {scoring === 'practice' && <p className="text-xs text-accent-amber m-0 mb-2">{PRACTICE_NOTE}</p>}

      <div className="flex flex-col divide-y divide-white/[0.05]">
        {rows.map((s) => (
          <Link key={s.id} to={`/scenarios/${s.slug}`} className="flex items-center gap-2 py-2.5 text-sm text-surface-300 hover:text-accent-cyan hover:bg-white/[0.03] rounded-md px-1">
            {s.completed
              ? <CheckCircle2 size={13} className="text-accent-green shrink-0" aria-label="Solved" />
              : <ChevronRight size={13} className="text-surface-500 shrink-0" aria-hidden="true" />}
            <span className="truncate flex-1">{s.title}</span>
            <span className="text-2xs text-surface-500 capitalize shrink-0">{s.difficulty}</span>
            {s.is_practice && <PracticeBadge />}
            {s.command_practice && <CommandPracticeBadge />}
          </Link>
        ))}
      </div>
      <Pagination currentPage={current} totalPages={totalPages} onPageChange={goTo} />
    </div>
  )
}
