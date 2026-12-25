import { useEffect, useRef, useState } from 'react'
import { tutorialApi } from '../api/tutorials'
import { projectApi } from '../api/projects'

const asList = (data, key) => (Array.isArray(data) ? data : (data?.[key] ?? []))

/** Tutorials and projects matching the header search, beside the lab results. */
export function useSearchExtras(query) {
  const [found, setFound] = useState([])
  const catalog = useRef(null)
  useEffect(() => {
    const q = query.trim().toLowerCase()
    if (q.length < 2) { setFound([]); return undefined }
    let active = true
    catalog.current ||= Promise.allSettled([
      Promise.resolve().then(() => tutorialApi.list()).then((d) => asList(d, 'tutorials')
        .map((t) => ({ kind: 'Tutorial', title: t.title, text: `${t.title} ${t.topic ?? ''}`, to: `/tutorials/${t.slug}` }))),
      Promise.resolve().then(() => projectApi.list()).then((d) => asList(d, 'projects')
        .map((p) => ({ kind: 'Project', title: p.title, text: p.title, to: `/projects/${p.slug}` }))),
    ]).then((parts) => parts.flatMap((p) => p.value ?? []))
    const timer = setTimeout(() => catalog.current.then((items) => {
      if (!active) return
      const words = q.split(/\s+/)
      const hits = items.filter((i) => words.every((w) => i.text.toLowerCase().includes(w)))
      setFound(['Tutorial', 'Project'].flatMap((kind) => hits.filter((h) => h.kind === kind).slice(0, 4)))
    }), 300)
    return () => { active = false; clearTimeout(timer) }
  }, [query])
  return found
}
