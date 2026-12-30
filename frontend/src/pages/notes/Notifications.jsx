import { useEffect } from 'react'
import LoadFailed from '../../components/LoadFailed'
import { useNotificationStore } from '../../store/notificationStore'
import { usePageTitle } from '../../hooks/usePageTitle'

export default function Notifications() {
  usePageTitle('Notifications')
  const { notifications, unreadCount, lastFetchError, loading, fetchNotifications, markAllRead, clearAll, dismiss } = useNotificationStore()
  useEffect(() => { fetchNotifications() }, [fetchNotifications])

  if (lastFetchError) return <LoadFailed what="your notifications" onRetry={fetchNotifications} />
  return (
    <div className="max-w-3xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <h1 className="text-2xl font-bold text-white m-0">Notifications</h1>
        <div className="flex gap-2">
          <button type="button" className="btn-secondary text-sm" disabled={!unreadCount} onClick={markAllRead}>Mark all read</button>
          <button type="button" className="btn-secondary text-sm" disabled={!notifications.length} onClick={clearAll}>Clear all</button>
        </div>
      </div>
      {!loading && !notifications.length && <p className="text-sm text-surface-500">Nothing to show.</p>}
      <ul className="list-none p-0 m-0 space-y-2">
        {notifications.map((n) => (
          <li key={n.id} className="glass-card rounded-xl p-4 flex justify-between gap-3">
            <div>
              <p className={`m-0 text-sm ${n.read ? 'text-surface-300' : 'font-semibold text-white'}`}>{n.title}</p>
              {n.message && <p className="m-0 text-sm text-surface-400">{n.message}</p>}
              <p className="m-0 text-xs text-surface-500">{new Date(n.created_at).toLocaleString()}</p>
            </div>
            <button type="button" className="text-xs text-surface-400 hover:text-white self-start" aria-label={`Dismiss ${n.title}`} onClick={() => dismiss(n.id)}>Dismiss</button>
          </li>
        ))}
      </ul>
    </div>
  )
}
