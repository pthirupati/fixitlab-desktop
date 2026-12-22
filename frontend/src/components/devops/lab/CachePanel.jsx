import { Trash2 } from 'lucide-react'
import { Btn, Card, Empty, Mono } from './ui'

/** Actions caches. A cache entry is immutable: an exact key match always restores it. */
export default function CachePanel({ view, act, busy }) {
  return (
    <Card title="Actions caches" className="max-w-4xl">
      <p className="text-xs text-slate-600 mb-2">Entries are matched by exact key first, then by the newest entry that starts with one of the restore-keys. An entry cannot be edited, only deleted.</p>
      {view.caches.length === 0 ? <Empty>No cache entries.</Empty> : (
        <table className="w-full text-xs" data-testid="cache-table">
          <thead><tr className="text-left text-slate-500"><th className="py-1">Key</th><th>Paths</th><th>Branch</th><th>Created</th><th /></tr></thead>
          <tbody>
            {view.caches.map((c) => (
              <tr key={c.id} className="border-t" style={{ borderColor: '#eaeef2' }}>
                <td className="py-1.5"><Mono>{c.key}</Mono></td><td><Mono>{c.paths.join(', ')}</Mono></td><td>{c.branch}</td><td className="text-slate-500">{c.created}</td>
                <td className="text-right"><Btn tone="danger" testId={`delete-cache-${c.id}`} disabled={busy} onClick={() => act('delete_cache', { id: c.id }, 'Cache entry deleted')}><Trash2 size={12} /> Delete</Btn></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}
