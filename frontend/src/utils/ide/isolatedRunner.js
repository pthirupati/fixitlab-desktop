/**
 * Where learner JavaScript and Python run.
 *
 * A Web Worker alone is not enough: it shares the app's origin, so code in it could
 * call the local API with the app's session and launch token. So each worker is
 * started from a hidden iframe with sandbox="allow-scripts" (no allow-same-origin):
 * the frame and its worker get an opaque origin, with no cookies or storage, and a
 * Content-Security-Policy that lets them connect to nothing but the Python runtime
 * files. The engine also refuses any request from such an origin.
 *
 * The page talks to the worker over its own MessagePort; removing the frame stops it.
 */

/** The policy of the sandbox. `runtime` is the absolute folder of the Python runtime, or '' for none. */
export function sandboxPolicy(runtime = '') {
  const from = runtime ? ` ${runtime}` : ''
  return [
    "default-src 'none'",
    `script-src 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:${from}`,
    'worker-src blob:',
    `connect-src ${runtime || "'none'"}`,
  ].join('; ')
}

export const SANDBOX_ATTR = 'allow-scripts'

// Starts the worker from the source it is sent and hands it the page's port.
const BOOT = `
addEventListener('message', function boot(event) {
  if (event.source !== parent || !event.data || !event.data.source) return;
  removeEventListener('message', boot);
  try {
    var worker = new Worker(URL.createObjectURL(new Blob([event.data.source], { type: 'application/javascript' })));
    worker.onerror = function (err) { parent.postMessage({ sandboxError: String(err.message || 'Worker error') }, '*'); };
    worker.postMessage(null, [event.ports[0]]);
  } catch (err) {
    parent.postMessage({ sandboxError: String(err && err.message || err) }, '*');
  }
});
`

export function sandboxDocument(runtime = '') {
  const policy = sandboxPolicy(runtime).replace(/"/g, '&quot;')
  return `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${policy}"><script>${BOOT}</script>`
}

// Wraps a worker body that defines `handle(data, reply)`.
const workerSource = (body) => `${body}
self.onmessage = (boot) => {
  const port = boot.ports[0];
  port.onmessage = (e) => handle(e.data, (message) => port.postMessage(message));
};
`

/**
 * Start a sandboxed worker. `onMessage(data)` receives its replies and `onError(text)`
 * a failure to run at all. Returns { post, dispose }.
 */
export function startSandbox(body, { runtime = '', onMessage, onError }) {
  if (typeof document === 'undefined' || typeof MessageChannel === 'undefined') {
    throw new Error('Web Worker unavailable in this browser.')
  }
  const frame = document.createElement('iframe')
  frame.setAttribute('sandbox', SANDBOX_ATTR) // before srcdoc: it decides the frame's origin
  frame.setAttribute('aria-hidden', 'true')
  frame.tabIndex = -1
  frame.style.display = 'none'
  const channel = new MessageChannel()
  channel.port1.onmessage = (e) => onMessage(e.data)
  const onFrame = (e) => {
    if (e.source === frame.contentWindow && e.data && e.data.sandboxError) onError(e.data.sandboxError)
  }
  window.addEventListener('message', onFrame)
  // Messages sent on the port before the worker takes it are queued, not lost.
  frame.onload = () => {
    frame.onload = null
    // '*' because an opaque origin cannot be named; the message carries only the worker's source.
    frame.contentWindow.postMessage({ source: workerSource(body) }, '*', [channel.port2])
  }
  frame.srcdoc = sandboxDocument(runtime)
  document.body.appendChild(frame)
  return {
    post: (message) => channel.port1.postMessage(message),
    dispose: () => {
      window.removeEventListener('message', onFrame)
      channel.port1.close()
      frame.remove()
    },
  }
}

/** One job in a fresh sandbox. Resolves { data }, { error } or { timedOut: true }. */
export function runOnce(body, job, timeoutMs) {
  return new Promise((resolve) => {
    let sandbox = null
    let timer = null
    const done = (result) => {
      clearTimeout(timer)
      sandbox?.dispose()
      resolve(result)
    }
    try {
      sandbox = startSandbox(body, {
        onMessage: (data) => done({ data }),
        onError: (error) => done({ error }),
      })
    } catch (err) {
      resolve({ error: String(err.message || err) })
      return
    }
    timer = setTimeout(() => done({ timedOut: true }), timeoutMs)
    sandbox.post(job)
  })
}
