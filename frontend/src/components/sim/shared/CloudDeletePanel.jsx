import { Trash2 } from 'lucide-react'
import { useConfirm } from '../../../hooks/useConfirm'

// Which resource kinds each console page can delete: [delete_resource kind, state collection].
const PAGES = {
  azure: {
    overview: [['resource_group', 'resource_groups'], ['public_ip', 'public_ips']],
    networking: [['subnet', 'vnets'], ['vnet', 'vnets'], ['nsg', 'nsgs']],
    loadbalancers: [['load_balancer', 'load_balancers']],
    storage: [['storage_account', 'storage_accounts']],
    keyvault: [['key_vault', 'key_vaults']],
    disks: [['disk', 'disks'], ['snapshot', 'snapshots']],
  },
  gcp: {
    networking: [['subnet', 'networks'], ['network', 'networks'], ['forwarding_rule', 'forwarding_rules']],
    disks: [['disk', 'disks'], ['snapshot', 'snapshots']],
  },
}

export function deletableItems(provider, nav, st) {
  return (PAGES[provider]?.[nav] || []).flatMap(([kind, key]) => {
    const rows = st?.[key] || []
    if (kind === 'subnet') return rows.flatMap((net) => (net.subnets || []).map((s) => ({ kind, name: s.name, parent: net.name })))
    return rows.map((r) => ({ kind, name: r.name }))
  }).filter((item) => item.name)
}

/** Delete controls for a sandbox console page. Graded labs have none (the server refuses too). */
export default function CloudDeletePanel({ provider, nav, st, busy, onDelete }) {
  const { confirm, ConfirmPortal } = useConfirm()
  const items = st?.graded ? [] : deletableItems(provider, nav, st)
  if (!items.length) return null

  const remove = async (item) => {
    const extra = item.kind === 'resource_group' ? ' Everything inside it is deleted too.' : ''
    if (await confirm({ message: `Delete ${item.kind.replace(/_/g, ' ')} "${item.name}"?${extra}`, danger: true, confirmLabel: 'Delete' })) onDelete(item)
  }

  return (
    <details className="mt-5 rounded border border-slate-300 bg-white text-slate-800 p-3" data-testid="cloud-delete">
      <summary className="cursor-pointer text-sm font-semibold">Delete resources ({items.length})</summary>
      <ul className="mt-2 space-y-1 text-xs">
        {items.map((item) => (
          <li key={`${item.kind}/${item.parent || ''}/${item.name}`} className="flex items-center justify-between gap-2 border-b border-slate-200 py-1">
            <span>{item.kind.replace(/_/g, ' ')}: <span className="font-mono">{item.parent ? `${item.parent}/` : ''}{item.name}</span></span>
            <button type="button" disabled={busy} onClick={() => remove(item)} aria-label={`Delete ${item.kind} ${item.name}`}
              className="inline-flex items-center gap-1 rounded border border-red-300 px-2 py-0.5 text-red-700 disabled:opacity-50">
              <Trash2 size={11} /> Delete
            </button>
          </li>
        ))}
      </ul>
      <ConfirmPortal />
    </details>
  )
}
