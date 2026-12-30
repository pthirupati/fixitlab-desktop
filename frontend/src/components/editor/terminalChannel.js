/**
 * The editor over a lab terminal's socket. The server announces an editor with an escape sequence the terminal never
 * displays (OSC 7777); writes and quits go back as {"editor": {...}} frames and are answered the same way.
 */
export const EDITOR_OSC = 7777

export function parseEditorOsc(data) {
  const at = String(data).indexOf(';')
  if (at < 0) return null
  try {
    const bytes = Uint8Array.from(atob(data.slice(at + 1)), (c) => c.charCodeAt(0))
    return { kind: data.slice(0, at), payload: JSON.parse(new TextDecoder().decode(bytes)) }
  } catch {
    return null
  }
}

export function createEditorChannel({ send, onOpen, timeoutMs = 15000 }) {
  let counter = 0
  const waiting = new Map()
  let openId = null
  return {
    receive(data) {
      const message = parseEditorOsc(data)
      if (!message) return true
      if (message.kind === 'open') {
        // Announced again after a reconnect: the editor already on screen keeps its buffer.
        if (message.payload.id !== openId) {
          openId = message.payload.id
          onOpen(message.payload)
        }
      } else if (message.kind === 'result') {
        waiting.get(message.payload.request)?.(message.payload)
        waiting.delete(message.payload.request)
      }
      return true
    },
    request(frame) {
      counter += 1
      const request = counter
      return new Promise((resolve) => {
        const fail = () => resolve({ ok: false, message: 'E999: no answer from the lab: the file may not be saved. Try :w again.' })
        const timer = setTimeout(() => { waiting.delete(request); fail() }, timeoutMs)
        waiting.set(request, (answer) => { clearTimeout(timer); resolve(answer) })
        if (!send({ editor: { ...frame, session: openId, request } })) {
          clearTimeout(timer)
          waiting.delete(request)
          fail()
        }
      })
    },
    close() { openId = null },
  }
}
