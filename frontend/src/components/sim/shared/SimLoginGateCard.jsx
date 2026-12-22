import { useEffect, useRef } from 'react'

const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'

/**
 * Accessibility shell for simulator sign-in cards.
 *
 * The card is rendered inline in the console panel with the lab chrome
 * (Hints / Check / Stop ...) still visible and operable above it, so it is a
 * NON-modal dialog: focus moves to the first field on open, Escape calls
 * `onClose` when provided, and Tab is free to reach the surrounding lab
 * controls. (It used to be `aria-modal` with a focus trap and no Escape exit
 * inside the lab runner, so keyboard users could not reach Hints/Check/Stop
 * until they signed in.)
 */
export default function SimLoginGateCard({
  title,
  onClose,
  className = 'bg-white rounded-lg shadow-2xl w-full max-w-[400px] overflow-hidden',
  children,
}) {
  const panelRef = useRef(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const panel = panelRef.current
    const initial = panel?.querySelector(FOCUSABLE)
    if (initial) initial.focus()
    else if (panel) panel.focus()
  }, [])

  const onKeyDown = (e) => {
    if (e.key === 'Escape' && onCloseRef.current) {
      e.stopPropagation()
      onCloseRef.current()
    }
  }

  return (
    <div
      ref={panelRef}
      tabIndex={-1}
      role="dialog"
      aria-label={title}
      onKeyDown={onKeyDown}
      className={`${className} outline-none`}
    >
      {children}
    </div>
  )
}
