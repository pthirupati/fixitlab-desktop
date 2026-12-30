/** The editor pulls in CodeMirror, so consoles load it only when a file is actually opened. */
import { Suspense, lazy } from 'react'

const TerminalEditor = lazy(() => import('./TerminalEditor'))

export default function LazyTerminalEditor(props) {
  return (
    <Suspense fallback={<div className="absolute inset-0 z-30 bg-black text-gray-300 font-mono text-xs p-2">Opening editor...</div>}>
      <TerminalEditor {...props} />
    </Suspense>
  )
}
