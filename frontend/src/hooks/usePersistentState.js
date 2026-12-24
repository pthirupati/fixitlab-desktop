import { useCallback, useState } from 'react'

/** useState remembered across launches (layout preferences such as collapsed panels and widths). */
export function usePersistentState(key, initial) {
  const [value, setValue] = useState(() => {
    try {
      const saved = localStorage.getItem(key)
      return saved === null ? initial : JSON.parse(saved)
    } catch { return initial }
  })
  const set = useCallback((next) => {
    setValue((prev) => {
      const resolved = typeof next === 'function' ? next(prev) : next
      try { localStorage.setItem(key, JSON.stringify(resolved)) } catch { /* storage full or blocked */ }
      return resolved
    })
  }, [key])
  return [value, set]
}
