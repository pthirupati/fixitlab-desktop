/**
 * The editor for consoles that run one command per request: the command's answer carries an `editor` descriptor,
 * saving calls the console's own API, and leaving the editor optionally applies what was written (kubectl edit).
 */
import { useCallback, useRef, useState } from 'react'
import LazyTerminalEditor from './LazyTerminalEditor'

const reason = (res, error) => res?.message || res?.error
  || error?.response?.data?.message || error?.response?.data?.error || ''

export function useCommandEditor({ save, apply, onClose } = {}) {
  const [session, setSession] = useState(null)
  const written = useRef(null)
  const cameFrom = useRef(null)

  const open = useCallback((descriptor) => {
    written.current = null
    cameFrom.current = document.activeElement
    setSession(descriptor || null)
  }, [])

  const write = async (content, options) => {
    try {
      const res = await save(session, content, options)
      if (!res || res.ok === false) return { ok: false, message: reason(res) }
      written.current = content
      return { ok: true, message: res.message || '' }
    } catch (error) {
      return { ok: false, message: reason(null, error) }
    }
  }

  const finish = async () => {
    if (!apply || session.apply !== 'manifest') {
      if (!save.endsSession) return { done: '' }
      try {
        const res = await save.endsSession(session)
        return { done: res?.done || '' }
      } catch {
        return { done: '' }
      }
    }
    if (written.current === null || written.current === session.content) return { done: 'Edit cancelled, no changes made.' }
    try {
      const res = await apply(session, written.current)
      if (!res || res.ok === false || res.exit_code) return { reopen: true, message: reason(res) || res?.output || 'error: the change was not applied' }
      return { done: res.output || res.message || '' }
    } catch (error) {
      return { reopen: true, message: reason(null, error) || 'error: the change was not applied' }
    }
  }

  const close = (done) => {
    const closed = session
    setSession(null)
    onClose?.(done, closed)
    // back to the command line the editor was opened from
    const from = cameFrom.current
    setTimeout(() => { if (from?.isConnected && from !== document.body) from.focus() }, 0)
  }

  const overlay = session ? (
    <div className="fixed inset-2 sm:inset-8 z-[200] rounded-lg overflow-hidden border border-slate-600 shadow-2xl bg-black">
      <div className="relative h-full">
        <LazyTerminalEditor key={session.id} session={session} write={write} finish={finish} onClose={close} />
      </div>
    </div>
  ) : null

  return { open, overlay, session }
}
