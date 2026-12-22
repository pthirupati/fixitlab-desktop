import { useCallback, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import { labApi } from '../api/labs'

/**
 * Per-hint thumbs up/down for a lab session, persisted through
 * POST/DELETE /labs/<id>/hints/<order>/feedback/.
 *
 * Optimistic: the vote shows immediately; if the server rejects it the
 * previous value is restored and a toast explains, so the control never
 * displays a vote that was not saved. Clicking the active thumb retracts it.
 */
export default function useHintFeedback(sessionId) {
  const [feedback, setFeedbackState] = useState({})
  const votes = useRef({}) // synchronous mirror of `feedback`
  const reqs = useRef({}) // order -> newest request id (ignore stale rollbacks)

  const setVote = useCallback((order, value) => {
    votes.current = { ...votes.current, [order]: value }
    setFeedbackState(votes.current)
  }, [])

  const mark = useCallback(async (order, value) => {
    const previous = votes.current[order] || ''
    const next = previous === value ? '' : value
    const reqId = (reqs.current[order] || 0) + 1
    reqs.current[order] = reqId
    setVote(order, next)
    try {
      await labApi.rateHint(sessionId, order, next)
    } catch {
      if (reqs.current[order] === reqId) setVote(order, previous)
      toast.error("Couldn't save your hint feedback. Please try again.")
    }
  }, [sessionId, setVote])

  // Fill from the server's `feedback` field without clobbering a vote the
  // learner has just made.
  const seed = useCallback((tiers) => {
    const saved = {}
    for (const t of tiers || []) if (t.feedback) saved[t.order] = t.feedback
    votes.current = { ...saved, ...votes.current }
    setFeedbackState(votes.current)
  }, [])

  return { feedback, mark, seed }
}
