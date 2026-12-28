import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'
import toast from 'react-hot-toast'

/** Shows the "lab completed" / "lab expired" message on the page a lab returns to. */
export default function useLabReturnToast() {
  const { state } = useLocation()
  useEffect(() => {
    if (!state?.labExpired && !state?.labCompleted) return
    if (state.labExpired) {
      toast('Lab time completed — the environment has been terminated. You can try again anytime!', { id: 'lab-return', duration: 7000 })
    } else {
      toast.success(state.score != null ? `Challenge solved! Score: ${state.score}` : 'Challenge solved! Great work.', { id: 'lab-return', duration: 7000 })
    }
    // Clear it so a reload does not announce the same lab again.
    window.history.replaceState({ ...window.history.state, usr: null }, '')
  }, [state])
}
