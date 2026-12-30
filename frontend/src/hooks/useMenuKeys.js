import { useEffect, useRef } from 'react'

const ITEMS = '[role="menuitem"]:not([aria-disabled="true"]):not(:disabled)'

/** Keyboard for a popup menu: focus moves in, arrows move, Escape closes and focus returns. */
export function useMenuKeys(open, onClose) {
  const ref = useRef(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  useEffect(() => {
    const menu = ref.current
    if (!open || !menu) return undefined
    const opener = document.activeElement
    menu.querySelector(ITEMS)?.focus()
    const onKey = (e) => {
      if (e.key === 'Escape' || e.key === 'Tab') {
        e.preventDefault()
        e.stopPropagation()
        onCloseRef.current?.()
        return
      }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      e.preventDefault()
      const items = [...menu.querySelectorAll(ITEMS)]
      if (!items.length) return
      const at = items.indexOf(document.activeElement)
      const next = at + (e.key === 'ArrowDown' ? 1 : -1)
      items[(next + items.length) % items.length].focus()
    }
    menu.addEventListener('keydown', onKey)
    return () => {
      menu.removeEventListener('keydown', onKey)
      // Only if the menu still held focus: an item may have opened something that took it.
      if (menu.contains(document.activeElement) || document.activeElement === document.body) opener?.focus?.()
    }
  }, [open])
  return ref
}
