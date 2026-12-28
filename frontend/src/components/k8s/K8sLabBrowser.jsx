import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, RotateCw } from 'lucide-react'
import { k8sApi } from '../../api/k8s'

export const LAB_BROWSER_NAV = 'fixitlab:lab-browser-nav'
/** Scripts run, but the page has no origin of its own to reach the app with and no way to open a connection. */
export const LAB_BROWSER_SANDBOX = 'allow-scripts allow-forms'

const HEAD = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<script>
document.addEventListener('click', function (e) {
  var a = e.target.closest && e.target.closest('a[href]');
  if (!a || a.getAttribute('href').charAt(0) === '#') return;
  e.preventDefault();
  parent.postMessage({ type: '${LAB_BROWSER_NAV}', href: a.getAttribute('href') }, '*');
}, true);
document.addEventListener('submit', function (e) {
  e.preventDefault();
  var method = (e.target.method || 'get').toUpperCase();
  var href = e.target.getAttribute('action') || '';
  var data = new URLSearchParams(new FormData(e.target)).toString();
  var body = '';
  if (method === 'POST') body = data;
  else if (data) href = href.split('?')[0] + '?' + data;
  parent.postMessage({ type: '${LAB_BROWSER_NAV}', href: href, method: method, body: body }, '*');
}, true);
</script>`

/** The bridge and policy go before anything of the page's own. */
export function pageDocument(body) {
  const doctype = /^\s*<!doctype[^>]*>/i.exec(body)?.[0] || ''
  return `${doctype}${HEAD}${body.slice(doctype.length)}`
}

/** Addresses the cluster currently offers from outside. */
export function exposedAddresses(cluster, forwards = []) {
  const out = []
  for (const s of cluster?.services || []) {
    const port = s.ports?.[0]?.port
    if (s.externalIP && s.externalIP !== '<none>' && s.namespace !== 'ingress-nginx') {
      out.push({ url: `http://${s.externalIP}${port && port !== 80 ? `:${port}` : ''}`, label: `${s.namespace}/${s.name} (LoadBalancer)` })
    } else if (s.type === 'NodePort' && s.ports?.[0]?.nodePort && cluster.nodes?.[0]?.internalIP) {
      out.push({ url: `http://${cluster.nodes[0].internalIP}:${s.ports[0].nodePort}`, label: `${s.namespace}/${s.name} (NodePort)` })
    }
  }
  for (const ingress of cluster?.ingresses || []) {
    for (const rule of ingress.rules || []) {
      if (rule.host && !rule.host.includes('*')) {
        out.push({ url: `http://${rule.host}${rule.path || '/'}`, label: `${ingress.namespace}/${ingress.name} (Ingress)` })
      }
    }
  }
  for (const f of forwards) out.push({ url: `http://localhost:${f.local}`, label: `port-forward ${f.kind.toLowerCase()}/${f.name}` })
  return out
}

export default function K8sLabBrowser({ sessionId, cluster, forwards = [] }) {
  const [address, setAddress] = useState('')
  const [page, setPage] = useState(null)
  const [history, setHistory] = useState([])
  const [loading, setLoading] = useState(false)
  const frameRef = useRef(null)
  const sequence = useRef(0)

  const load = useCallback(async (url, { method = 'GET', body = '', remember = true } = {}) => {
    const target = String(url || '').trim()
    if (!target) return
    const mine = ++sequence.current
    setLoading(true)
    let next
    try {
      const res = await (body ? k8sApi.browse(sessionId, target, method, body) : k8sApi.browse(sessionId, target, method))
      next = res?.page || { ok: false, error: res?.error || 'The page could not be loaded' }
    } catch (e) {
      next = { ok: false, error: e?.response?.data?.error || 'The page could not be loaded' }
    }
    if (mine !== sequence.current) return // a newer request is on its way
    const shown = next.url || target
    setAddress(shown)
    setPage(next)
    if (remember) setHistory((h) => (h[h.length - 1] === shown ? h : [...h.slice(-30), shown]))
    setLoading(false)
  }, [sessionId])

  const pageUrl = page?.url || ''
  useEffect(() => {
    const onMessage = (event) => {
      // Only the page in this frame may navigate it.
      if (!frameRef.current || event.source !== frameRef.current.contentWindow || event.data?.type !== LAB_BROWSER_NAV) return
      let next
      try {
        next = new URL(String(event.data.href || ''), pageUrl)
      } catch {
        return
      }
      if (next.protocol !== 'http:' && next.protocol !== 'https:') return
      const post = event.data.method === 'POST'
      load(next.href, { method: post ? 'POST' : 'GET', body: post ? String(event.data.body || '') : '' })
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [load, pageUrl])

  const back = () => {
    if (history.length < 2) return
    const previous = history[history.length - 2]
    setHistory(history.slice(0, -1))
    load(previous, { remember: false })
  }

  const suggestions = exposedAddresses(cluster, forwards)
  const html = page?.ok && page.content_type === 'text/html'

  return (
    <div className="flex flex-col gap-2 h-[62vh] min-h-[320px]" data-testid="k8s-lab-browser">
      <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); load(address) }}>
        <button type="button" className="k8s-btn-ghost" aria-label="Back" disabled={history.length < 2 || loading} onClick={back}><ArrowLeft size={13} /></button>
        <button type="button" className="k8s-btn-ghost" aria-label="Reload" disabled={!pageUrl || loading} onClick={() => load(pageUrl, { remember: false })}><RotateCw size={13} /></button>
        <input aria-label="Address" className="flex-1 min-w-0 border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900"
          value={address} onChange={(e) => setAddress(e.target.value)} placeholder="http://203.0.113.51" spellCheck={false} />
        <button type="submit" className="k8s-btn-primary px-3 py-1 text-xs" disabled={loading || !address.trim()}>{loading ? 'Loading…' : 'Go'}</button>
      </form>
      <div className="flex flex-wrap items-center gap-1 text-xs text-slate-600">
        {suggestions.length === 0 && <span>Nothing is exposed yet: create a LoadBalancer or NodePort service, an Ingress, or run kubectl port-forward.</span>}
        {suggestions.map((s) => (
          <button key={`${s.label}-${s.url}`} type="button" className="k8s-btn-ghost" title={s.label} onClick={() => load(s.url)}>{s.url}</button>
        ))}
      </div>
      {page && (
        <p className="text-[11px] text-slate-500" data-testid="k8s-browser-status">
          {page.status ? `HTTP ${page.status}` : 'No response'}{page.route ? ` via ${page.route}` : ''}
          {page.trace?.length ? ` (${page.trace.join('; ')})` : ''}
        </p>
      )}
      <div className="flex-1 min-h-0 border border-slate-300 rounded bg-white overflow-hidden">
        {!page && <p className="p-4 text-xs text-slate-500">This browser only reaches your simulated cluster. It has no cookies or storage, and opens no network connection.</p>}
        {page && !page.ok && <p className="p-4 text-sm text-rose-700" role="alert">{page.error}</p>}
        {html && <iframe ref={frameRef} title="Deployed application" sandbox={LAB_BROWSER_SANDBOX} srcDoc={pageDocument(page.body)} className="w-full h-full border-0" />}
        {page?.ok && !html && <pre className="p-3 text-xs whitespace-pre-wrap overflow-auto h-full text-slate-900" data-testid="k8s-browser-text">{page.body}</pre>}
      </div>
    </div>
  )
}
