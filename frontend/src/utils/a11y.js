/**
 * Keyboard access for click targets that cannot be a <button>: table rows, tiles and
 * tree rows whose markup a simulator's styling depends on. Prefer a real <button>.
 * Spread the result onto the element instead of writing onClick on it; the
 * `local/no-mouse-only-click` lint rule rejects a bare onClick.
 */

const fire = (el, type, init) => el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, ...init }))

function openContextMenu(el) {
  const box = el.getBoundingClientRect()
  fire(el, 'contextmenu', { button: 2, clientX: box.left + 8, clientY: box.bottom })
}

/**
 * A focusable element activated by Enter or Space. With `onDoubleClick`, Space clicks
 * (selects) and Enter opens. Shift+F10 opens the element's context menu; `menu: true`
 * marks an element whose only action is that menu. Pass `role: null` for rows and
 * cells, so the table keeps its semantics.
 */
export function pressable(onClick, { onDoubleClick, role = 'button', menu = false } = {}) {
  if (!onClick && !onDoubleClick && !menu) return {}
  return {
    ...(role ? { role } : {}),
    tabIndex: 0,
    ...(onClick ? { onClick } : {}),
    ...(onDoubleClick ? { onDoubleClick } : {}),
    onKeyDown: (e) => {
      // Keys typed into a button or checkbox inside the element belong to that control.
      if (e.target !== e.currentTarget) return
      const el = e.currentTarget
      if (e.key === 'F10' && e.shiftKey) {
        e.preventDefault()
        openContextMenu(el)
        return
      }
      if (e.key !== 'Enter' && e.key !== ' ') return
      e.preventDefault()
      if (onDoubleClick && (e.key === 'Enter' || !onClick)) fire(el, 'dblclick')
      else if (onClick) fire(el, 'click')
      else openContextMenu(el)
    },
  }
}

/**
 * A mouse shortcut for something the keyboard already reaches another way: a dialog
 * backdrop (Escape closes it), a click that only keeps an event from bubbling, or a
 * click on a terminal that moves focus to its input. Never the only way to do anything.
 */
export function mouseOnly(onClick, onDoubleClick) {
  return { onClick, onDoubleClick }
}

/** Keyboard activation for a control that already acts on mousedown, where a click handler would act twice. */
export function keyPressable(activate) {
  return {
    role: 'button',
    tabIndex: 0,
    onKeyDown: (e) => {
      if (e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return
      e.preventDefault()
      activate()
    },
  }
}

/**
 * A row of a tree. Enter or Space selects it; Right opens and Left closes the branch,
 * which the mouse does with the arrow beside the name. Leave `expanded` out for a leaf.
 */
export function treeRow(onSelect, { expanded, onToggle } = {}) {
  const press = pressable(onSelect)
  const branch = expanded !== undefined
  return {
    ...press,
    role: 'button',
    tabIndex: 0,
    ...(branch ? { 'aria-expanded': !!expanded } : {}),
    onKeyDown: (e) => {
      if (branch && e.target === e.currentTarget && e.key === (expanded ? 'ArrowLeft' : 'ArrowRight')) {
        e.preventDefault()
        onToggle?.()
        return
      }
      press.onKeyDown?.(e)
    },
  }
}
