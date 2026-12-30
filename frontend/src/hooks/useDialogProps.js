import { useModalA11y } from '../components/ConfirmModal'

/**
 * Dialog semantics for a panel that keeps its own markup: spread the result on the panel.
 * Focus moves in and is trapped, Escape calls `onClose`, and focus returns on close.
 */
export function useDialogProps(label, onClose, open = true) {
  const ref = useModalA11y(open, onClose)
  return { ref, tabIndex: -1, role: 'dialog', 'aria-modal': true, 'aria-label': label }
}
