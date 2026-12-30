// Pure helpers for the CMDB and datacenter views. Both read the same records, so they cannot disagree.

export const kindLabel = (kind) => (kind || '').replace(/_/g, ' ')

export const locationText = (ci) => {
  const at = ci.location
  if (!at) return ''
  return `${ci.site.toUpperCase()} · ${at.room} · rack ${at.rack}${at.u ? ` U${at.u}` : ''}`
}

const HAYSTACK = ['name', 'kind', 'role', 'owner', 'ip', 'mgmt_ip', 'serial', 'asset_tag', 'vendor', 'model', 'os', 'environment']

export function matches(ci, text) {
  const words = text.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const hay = [
    ...HAYSTACK.map((key) => ci[key]), kindLabel(ci.kind), locationText(ci),
    ...(ci.aliases || []), ...(ci.interfaces || []).map((i) => i.ip), ...(ci.services || []),
  ].join(' ').toLowerCase()
  return words.every((word) => hay.includes(word))
}

/** {room name: {rack id: [records, top of the rack first]}} of the physical records on one site. */
export function rooms(items, site) {
  const out = {}
  for (const ci of items) {
    if (!ci.location || ci.site !== site) continue
    const { room, rack } = ci.location
    out[room] ||= {}
    out[room][rack] ||= []
    out[room][rack].push(ci)
  }
  for (const racks of Object.values(out)) {
    for (const list of Object.values(racks)) list.sort((a, b) => (b.location.u || 0) - (a.location.u || 0))
  }
  return out
}
