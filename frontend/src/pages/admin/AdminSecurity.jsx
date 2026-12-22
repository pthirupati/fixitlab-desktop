import { useState, useEffect } from 'react'
import { adminApi } from '../../api/admin'
import { AdminPageHeader } from '../../components/design'
import { useModalA11y } from '../../components/ConfirmModal'
import { Shield, AlertTriangle, Lock, CreditCard, RotateCcw, Mail, KeyRound, Ban, Globe, X, ChevronRight, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'

// `clear` is the backend action key that resets/deletes the records behind the
// metric. Metrics without a `clear` action (e.g. successful logins) get no button.
const METRIC_KEYS = [
  { key: 'login_failed', label: 'Failed logins', icon: Lock, color: 'text-red-400', clear: 'clear_failed_logins' },
  { key: 'login_success', label: 'Successful logins', icon: Shield, color: 'text-green-400' },
  { key: 'otp_failed', label: 'OTP failures', icon: KeyRound, color: 'text-orange-400', clear: 'clear_otp_failures' },
  { key: 'payment_failed', label: 'Payment failures', icon: CreditCard, color: 'text-orange-400', clear: 'clear_payment_failures' },
  { key: 'email_failed', label: 'Email failures', icon: Mail, color: 'text-red-300', clear: 'clear_delivery_failures' },
  { key: 'rate_limit_hits', label: 'Rate limit hits', icon: AlertTriangle, color: 'text-amber-400', clear: 'clear_rate_limit_hits' },
  { key: 'lab_resets', label: 'Lab resets', icon: RotateCcw, color: 'text-amber-400', clear: 'clear_lab_resets' },
  { key: 'security_alerts', label: 'Security alerts', icon: AlertTriangle, color: 'text-purple-400', clear: 'clear_security_alerts' },
]

export default function AdminSecurity() {
  const [metrics, setMetrics] = useState(null)
  const [days, setDays] = useState(7)
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [clearingEmails, setClearingEmails] = useState(false)
  const [clearingMetric, setClearingMetric] = useState(null)
  const [blockIp, setBlockIp] = useState('')
  const [blockUserEmail, setBlockUserEmail] = useState('')
  const [blockCountry, setBlockCountry] = useState('')

  const closeDetail = () => setDetail(null)
  const detailDialogRef = useModalA11y(!!detail, closeDetail)

  const loadData = async () => {
    setLoading(true)
    setLoadFailed(false)
    try {
      setMetrics(await adminApi.getSecurityMetrics(days))
    } catch {
      setLoadFailed(true)
      toast.error('Failed to load security metrics')
    } finally {
      setLoading(false)
    }
  }

  const handleBlockUser = async (email, block = true) => {
    if (!email?.trim()) return
    try {
      await adminApi.securityAction({
        action: block ? 'block_user' : 'unblock_user',
        email: email.trim(),
      })
      toast.success(block ? `Blocked ${email}` : `Unblocked ${email}`)
      setBlockUserEmail('')
    } catch {
      toast.error('User action failed')
    }
  }

  // Clear/reset the records behind a single metric (or all metrics).
  const clearMetric = async (action, label) => {
    const isAll = action === 'clear_all'
    const msg = isAll
      ? 'Clear ALL security metrics? This permanently deletes the underlying failed-login, OTP, payment, email, rate-limit, lab-reset, and alert records.'
      : `Clear "${label}"? This permanently deletes the underlying records and cannot be undone.`
    if (!confirm(msg)) return
    setClearingMetric(action)
    try {
      const res = await adminApi.clearSecurityMetric(action)
      toast.success(`Cleared ${res.cleared ?? 0} record(s)`)
      setDetail(null)
      await loadData()
    } catch {
      toast.error('Clear failed')
    } finally {
      setClearingMetric(null)
    }
  }

  useEffect(() => { loadData() }, [days])

  const openDetail = async (metricKey) => {
    setDetailLoading(true)
    setDetail({ metric: metricKey, rows: [] })
    try {
      const data = await adminApi.getSecurityDetail(metricKey, days)
      // Backend returns { detail: '...', rows: [] } — normalise to metric key
      setDetail({ metric: data.detail || metricKey, rows: data.rows || [] })
    } catch {
      toast.error('Failed to load details')
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }

  const handleBlockIp = async (ip) => {
    try {
      const res = await adminApi.securityAction({ action: 'block_ip', ip })
      setMetrics(m => ({ ...m, blocked_ips: res.blocked_ips }))
      toast.success(`Blocked ${ip}`)
    } catch {
      toast.error('Block failed')
    }
  }

  const handleUnblockIp = async (ip) => {
    try {
      const res = await adminApi.securityAction({ action: 'unblock_ip', ip })
      setMetrics(m => ({ ...m, blocked_ips: res.blocked_ips }))
      toast.success(`Unblocked ${ip}`)
    } catch {
      toast.error('Unblock failed')
    }
  }

  // A failed load used to fall through to the spinner below and spin forever
  // (loading=false but metrics=null). Show the failure and a way to retry.
  if (!loading && !metrics && loadFailed) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3 text-center" role="alert">
        <h1 className="text-lg font-semibold text-white">Security metrics are unavailable</h1>
        <p className="text-sm text-surface-400">The metrics request failed. Check the backend logs, then retry.</p>
        <button type="button" onClick={loadData} className="btn-secondary text-sm">Retry</button>
      </div>
    )
  }

  if (loading || !metrics) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="w-8 h-8 border-2 border-accent-cyan border-t-transparent rounded-full animate-spin" />
      </div>
    )
  }

  const email = metrics.email_stats || {}

  return (
    <div className="space-y-6 animate-fade-in">
      <AdminPageHeader
        title="Security & Delivery"
        subtitle="Click any metric to inspect events, block IPs, or review delivery health"
        onRefresh={loadData}
        actions={
          <select className="input-field text-sm" value={days} onChange={e => setDays(Number(e.target.value))}>
            <option value={1}>Last 24 hours</option>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
          </select>
        }
      />

      <div className="glass-card p-4 flex items-start gap-3 border border-amber-500/30 bg-amber-500/5 text-sm">
        <AlertTriangle size={16} className="text-amber-400 mt-0.5 shrink-0" />
        <p className="text-amber-200">
          <strong>Rotate Credentials Reminder:</strong> Rotate DJANGO_SECRET_KEY, database passwords, and Redis credentials periodically. API keys in git history should be considered compromised.
        </p>
      </div>

      <div className="glass-card p-4 flex flex-wrap items-center gap-4 text-sm">
        <span className="text-surface-400">Gmail API:</span>
        <span className={email.gmail_ok ? 'text-accent-green' : 'text-accent-red'}>
          {email.gmail_configured ? (email.gmail_ok ? 'Connected' : `Error — ${email.gmail_message || 'refresh failed'}`) : 'Not configured'}
        </span>
        <span className="text-surface-500">|</span>
        <span className="text-surface-400">Emails sent: <strong className="text-white">{email.sent ?? 0}</strong></span>
        <span className="text-surface-400">Failed: <strong className="text-accent-red">{email.failed ?? 0}</strong></span>
        <button type="button" className="text-xs text-accent-cyan hover:underline" onClick={() => openDetail('email_failed')}>
          View email failures
        </button>
        <button
          type="button"
          disabled={clearingEmails}
          className="text-xs text-accent-red hover:underline disabled:opacity-50 disabled:cursor-not-allowed"
          onClick={async () => {
            setClearingEmails(true)
            try {
              const res = await adminApi.securityAction({ action: 'clear_email_failures' })
              toast.success(`Cleared ${res.cleared || 0} failed email log(s)`)
              loadData()
              setDetail(null)
            } catch { toast.error('Clear failed') } finally { setClearingEmails(false) }
          }}
        >
          {clearingEmails ? 'Clearing…' : 'Clear failures'}
        </button>
      </div>

      <div className="flex items-center justify-end">
        <button
          type="button"
          disabled={clearingMetric === 'clear_all'}
          onClick={() => clearMetric('clear_all', 'all metrics')}
          className="flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-accent-red/10 text-accent-red hover:bg-accent-red/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Trash2 size={13} /> {clearingMetric === 'clear_all' ? 'Clearing…' : 'Clear all metrics'}
        </button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        {METRIC_KEYS.map(({ key, label, icon: Icon, color, clear }) => (
          <div key={key} className="fx-stat-card p-4 group relative flex flex-col">
            <button
              type="button"
              onClick={() => openDetail(key)}
              className="text-left"
            >
              <Icon size={18} className={`${color} mb-2`} />
              <p className="text-2xl font-bold text-white">{metrics[key] ?? 0}</p>
              <p className="text-xs text-surface-400 mt-1 flex items-center justify-between">
                {label}
                <ChevronRight size={12} className="opacity-0 group-hover:opacity-100 transition-opacity" />
              </p>
            </button>
            {clear && (
              <button
                type="button"
                disabled={clearingMetric === clear}
                onClick={() => clearMetric(clear, label)}
                title={`Clear ${label}`}
                className="mt-2 inline-flex items-center gap-1 text-[11px] text-surface-500 hover:text-accent-red transition-colors disabled:opacity-50 disabled:cursor-not-allowed self-start"
              >
                <Trash2 size={11} /> {clearingMetric === clear ? 'Clearing…' : 'Clear'}
              </button>
            )}
          </div>
        ))}
      </div>

      {/* Block IP / country / user */}
      <div className="grid md:grid-cols-3 gap-4">
        <div className="glass-card p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2"><Ban size={16} /> Block user account</h2>
          <div className="flex gap-2">
            <input className="input-field flex-1 text-sm" placeholder="user@email.com" value={blockUserEmail} onChange={e => setBlockUserEmail(e.target.value)} />
            <button type="button" className="btn-primary text-sm" onClick={() => handleBlockUser(blockUserEmail, true)}>Block</button>
          </div>
        </div>
        <div className="glass-card p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2"><Ban size={16} /> Block IP address</h2>
          <div className="flex gap-2">
            <input className="input-field flex-1 text-sm font-mono" placeholder="203.0.113.42" value={blockIp} onChange={e => setBlockIp(e.target.value)} />
            <button type="button" className="btn-primary text-sm" onClick={() => { handleBlockIp(blockIp); setBlockIp('') }}>Block</button>
          </div>
          {(metrics.blocked_ips || []).length > 0 && (
            <div className="space-y-1 max-h-32 overflow-y-auto">
              {metrics.blocked_ips.map(ip => (
                <div key={ip} className="flex justify-between text-xs py-1 border-b border-surface-800">
                  <span className="font-mono text-red-400">{ip}</span>
                  <button type="button" className="text-surface-400 hover:text-white" onClick={() => handleUnblockIp(ip)}>Unblock</button>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="glass-card p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2"><Globe size={16} /> Block country (ISO code)</h2>
          <div className="flex gap-2">
            <input className="input-field flex-1 text-sm uppercase" placeholder="CN" maxLength={2} value={blockCountry} onChange={e => setBlockCountry(e.target.value)} />
            <button type="button" className="btn-secondary text-sm" onClick={async () => {
              try {
                const res = await adminApi.securityAction({ action: 'block_country', country: blockCountry })
                setMetrics(m => ({ ...m, blocked_countries: res.blocked_countries }))
                setBlockCountry('')
                toast.success('Country blocked')
              } catch { toast.error('Failed') }
            }}>Block</button>
          </div>
          {(metrics.blocked_countries || []).map(c => (
            <div key={c} className="flex justify-between text-xs">
              <span className="font-mono">{c}</span>
              <button type="button" className="text-surface-400 hover:text-white" onClick={async () => {
                const res = await adminApi.securityAction({ action: 'unblock_country', country: c })
                setMetrics(m => ({ ...m, blocked_countries: res.blocked_countries }))
              }}>Unblock</button>
            </div>
          ))}
        </div>
      </div>

      {metrics.suspicious_ips?.length > 0 && (
        <div className="glass-card p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-white">Threat IPs (5+ failed logins)</h2>
            <button
              type="button"
              disabled={clearingMetric === 'clear_lockouts'}
              onClick={() => clearMetric('clear_lockouts', 'lockouts / threat IPs')}
              className="flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-accent-red/10 text-accent-red hover:bg-accent-red/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Trash2 size={13} /> {clearingMetric === 'clear_lockouts' ? 'Clearing…' : 'Clear lockouts'}
            </button>
          </div>
          <div className="space-y-2">
            {metrics.suspicious_ips.map((row, i) => (
              <div key={i} className="flex justify-between items-center text-sm py-2 border-b border-surface-800 last:border-0">
                <span className="font-mono text-red-400">{row.ip_address}</span>
                <div className="flex items-center gap-3">
                  <span className="text-surface-400">{row.count} failures</span>
                  <button type="button" className="btn-secondary text-xs py-1 px-2" onClick={() => handleBlockIp(row.ip_address)}>Block</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Detail modal */}
      {detail && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm"
          onMouseDown={(e) => { if (e.target === e.currentTarget) closeDetail() }}
        >
          <div
            ref={detailDialogRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-label={`${detail.metric?.replace(/_/g, ' ')} — details`}
            className="glass-card w-full max-w-2xl max-h-[80vh] flex flex-col outline-none"
          >
            <div className="flex items-center justify-between p-4 border-b border-surface-700">
              <h3 className="font-semibold text-white capitalize">{detail.metric?.replace(/_/g, ' ')} — details</h3>
              <button type="button" onClick={closeDetail} aria-label="Close security details" className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center p-1 text-surface-400 hover:text-white"><X size={18} /></button>
            </div>
            <div className="overflow-y-auto p-4 space-y-2 flex-1">
              {detailLoading ? (
                <p className="text-surface-500 text-sm">Loading…</p>
              ) : (detail.rows || []).map((row, i) => (
                <div key={row.id || i} className="text-sm py-2 border-b border-surface-800/50">
                  <div className="flex flex-wrap gap-2 items-center">
                    <span className="text-surface-500">{new Date(row.created_at).toLocaleString()}</span>
                    {row.user__username && <span className="text-surface-300">@{row.user__username}</span>}
                    {row.to_email && <span className="text-accent-cyan">{row.to_email}</span>}
                    {row.ip_address && (
                      <>
                        <span className="font-mono text-surface-400">{row.ip_address}</span>
                        <button type="button" className="text-xs text-accent-red hover:underline" onClick={() => handleBlockIp(row.ip_address)}>Block IP</button>
                      </>
                    )}
                  </div>
                  {row.subject && <p className="text-white mt-0.5 font-medium">{row.subject}</p>}
                  {row.error && <p className="text-accent-red text-xs mt-0.5 whitespace-pre-wrap">{row.error}</p>}
                  {row.resource && <p className="text-surface-400 mt-0.5 truncate">{row.resource}</p>}
                </div>
              ))}
              {!detailLoading && !detail.rows?.length && (
                <p className="text-surface-500 text-sm">No events in this period.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
