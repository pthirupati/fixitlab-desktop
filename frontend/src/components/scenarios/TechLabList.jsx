import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, ChevronRight, Search } from 'lucide-react'
import Pagination from '../Pagination'
import { PracticeBadge, PRACTICE_NOTE } from '../practice/PracticeLab'

const PAGE_SIZE = 50
const DIFF_RANK = { easy: 0, medium: 1, hard: 2, expert: 3 }

/** Every lab of one technology, scored first, then practice: filterable and paged, nothing cut off. */
export default function TechLabList({ scored, practice, category, onCategoryChange }) {
  const [scoring, setScoring] = useState('all')
  const [difficulty, setDifficulty] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  // A topic picked elsewhere on the page starts from its first result.
  const [shownCategory, setShownCategory] = useState(category)
  if (category !== shownCategory) {
    setShownCategory(category)
    setPage(1)
  }

  const all = useMemo(() => [...scored, ...practice].sort((a, b) =>
    Number(!!a.is_practice) - Number(!!b.is_practice)
    || (DIFF_RANK[a.difficulty] ?? 9) - (DIFF_RANK[b.difficulty] ?? 9)
    || (a.title || '').localeCompare(b.title || '')), [scored, practice])
  const categories = useMemo(() => [...new Set(all.map((s) => s.category).filter(Boolean))].sort(), [all])

  const needle = search.trim().toLowerCase()
  const matches = all.filter((s) =>
    (scoring === 'all' || (scoring === 'practice') === !!s.is_practice)
    && (!difficulty || s.difficulty === difficulty)
    && (!category || (s.category || '').toLowerCase() === category.toLowerCase())
    && (!needle || `${s.title} ${s.category || ''} ${s.slug}`.toLowerCase().includes(needle)))
  const totalPages = Math.max(1, Math.ceil(matches.length / PAGE_SIZE))
  const current = Math.min(page, totalPages)
  const rows = matches.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE)

  const reset = (setter) => (value) => { setter(value); setPage(1) }
  const goTo = (next) => {
    setPage(next)
    document.getElementById('tech-lab-list')?.scrollIntoView({ block: 'start' })
  }

  return (
    <div id="tech-lab-list" className="scroll-mt-4">
      <div className="flex items-center justify-between gap-2 mb-3 flex-wrap">
        <h3 className="font-display font-bold text-base text-white m-0">All labs</h3>
        <div className="flex gap-2 flex-wrap" role="group" aria-label="Scoring">
          {[['all', 'All', all.length], ['scored', 'Scored', scored.length], ['practice', 'Practice', practice.length]].map(([value, label, count]) => (
            <button
              key={value}
              type="button"
              aria-pressed={scoring === value}
              onClick={() => reset(setScoring)(value)}
              className={`text-xs px-3 py-1.5 rounded-full border ${scoring === value ? 'border-accent-cyan text-accent-cyan bg-accent-cyan/10' : 'border-white/10 text-surface-400 hover:text-white'}`}
            >
              {label} ({count})
            </button>
          ))}
        </div>
      </div>

      <div className="flex gap-2 flex-wrap mb-2">
        <div className="relative flex-1 min-w-[180px]">
          <Search size={14} aria-hidden="true" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-surface-500 pointer-events-none" />
          <input type="search" aria-label="Search these labs" placeholder="Search these labs…" value={search}
            onChange={(e) => reset(setSearch)(e.target.value)} className="input-field pl-8 py-1.5 text-sm w-full" />
        </div>
        <select aria-label="Difficulty" value={difficulty} onChange={(e) => reset(setDifficulty)(e.target.value)} className="input-field py-1.5 text-sm w-auto">
          <option value="">Any difficulty</option>
          {Object.keys(DIFF_RANK).filter((d) => all.some((s) => s.difficulty === d)).map((d) => (
            <option key={d} value={d}>{d[0].toUpperCase() + d.slice(1)}</option>
          ))}
        </select>
        <select aria-label="Topic" value={category} onChange={(e) => reset(onCategoryChange)(e.target.value)} className="input-field py-1.5 text-sm w-auto max-w-[240px]">
          <option value="">All topics</option>
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>

      <p role="status" className="text-[11.5px] text-surface-400 m-0 mb-1">
        {matches.length === 0
          ? 'No labs match these filters.'
          : `Showing ${(current - 1) * PAGE_SIZE + 1}–${(current - 1) * PAGE_SIZE + rows.length} of ${matches.length} labs`}
      </p>
      {scoring === 'practice' && <p className="text-xs text-accent-amber m-0 mb-2">{PRACTICE_NOTE}</p>}

      <div className="flex flex-col divide-y divide-white/[0.05]">
        {rows.map((s) => (
          <Link key={s.id} to={`/scenarios/${s.slug}`} className="flex items-center gap-2 py-2.5 text-sm text-surface-300 hover:text-accent-cyan hover:bg-white/[0.03] rounded-md px-1">
            {s.user_progress?.completed
              ? <CheckCircle2 size={13} className="text-accent-green shrink-0" aria-label="Solved" />
              : <ChevronRight size={13} className="text-surface-500 shrink-0" aria-hidden="true" />}
            <span className="truncate flex-1">{s.title}</span>
            <span className="text-[11px] text-surface-500 capitalize shrink-0">{s.difficulty}</span>
            {s.is_practice && <PracticeBadge />}
          </Link>
        ))}
      </div>
      <Pagination currentPage={current} totalPages={totalPages} onPageChange={goTo} />
    </div>
  )
}
