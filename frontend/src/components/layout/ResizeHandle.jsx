/** Drag (or arrow-key) divider that resizes the panel on one side of it. */
export default function ResizeHandle({ label, value, min, max, onChange, edge = 'right' }) {
  const sign = edge === 'right' ? 1 : -1
  const clamp = (w) => Math.round(Math.min(max, Math.max(min, w)))

  const startDrag = (e) => {
    e.preventDefault()
    const x0 = e.clientX
    const move = (ev) => onChange(clamp(value + sign * (ev.clientX - x0)))
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
    }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onKeyDown = (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    e.preventDefault()
    onChange(clamp(value + sign * (e.key === 'ArrowRight' ? 24 : -24)))
  }

  return (
    // A focusable separator is the ARIA window-splitter pattern: arrow keys resize.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={value}
      aria-valuemin={min}
      aria-valuemax={max}
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      onPointerDown={startDrag}
      onKeyDown={onKeyDown}
      className="shrink-0 w-1.5 cursor-col-resize bg-surface-800 hover:bg-accent-cyan/60 focus-visible:bg-accent-cyan touch-none"
    />
  )
}
