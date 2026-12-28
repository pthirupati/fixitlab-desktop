import { useState } from 'react'
import { useAwsStore } from '../../store/awsStore'
import { Button, DataTable, SectionLabel } from '../../ui/primitives'

const TYPES = ['A', 'AAAA', 'CNAME', 'MX', 'TXT', 'NS', 'SRV', 'PTR']
const IPV4 = /^((25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(25[0-5]|2[0-4]\d|1?\d?\d)$/
const EMPTY = { name: '', type: 'A', value: '', ttl: 300 }

export default function RecordSets({ zone }) {
  const upsert = useAwsStore((s) => s.upsertRoute53Record)
  const remove = useAwsStore((s) => s.deleteRoute53Record)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [form, setForm] = useState(EMPTY)
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))
  const ttl = Number(form.ttl)

  let error = ''
  if (form.name && !/^[A-Za-z0-9_*.-]+$/.test(form.name)) error = 'Record name may use letters, numbers, dots, dashes, underscores and *.'
  else if (form.value && form.type === 'A' && !IPV4.test(form.value.trim())) error = 'An A record needs an IPv4 address.'
  else if (!Number.isInteger(ttl) || ttl < 0 || ttl > 2147483647) error = 'TTL must be a whole number of seconds.'
  const ready = form.name.trim() && form.value.trim() && !error

  const submit = () => {
    const res = upsert(zone.id, { name: form.name.trim(), type: form.type, value: form.value.trim(), ttl })
    if (res?.ok === false) { pushFlash('error', res.error?.str || res.error); return }
    pushFlash('success', `Saved ${form.type} record ${form.name.trim()} in ${zone.name}`)
    setForm(EMPTY)
  }

  return (
    <div className="aws-card" style={{ marginBottom: 16 }}>
      <SectionLabel>Records</SectionLabel>
      <DataTable
        columns={[
          { key: 'name', label: 'Record name', render: (r) => `${r.name}.${zone.name}` },
          { key: 'type', label: 'Type' },
          { key: 'value', label: 'Value' },
          { key: 'ttl', label: 'TTL' },
          {
            key: 'actions', label: '', sortable: false, render: (r) => (
              <span style={{ display: 'flex', gap: 8 }}>
                <Button onClick={() => setForm({ name: r.name, type: r.type, value: r.value, ttl: r.ttl })}>Edit</Button>
                <Button variant="danger" onClick={() => {
                  const res = remove(zone.id, r.name, r.type)
                  if (res?.ok === false) pushFlash('error', res.error?.str || res.error)
                  else pushFlash('success', `Deleted ${r.type} record ${r.name}`)
                }}>Delete record</Button>
              </span>
            ),
          },
        ]}
        rows={zone.recordSets || []}
        getRowKey={(r) => `${r.name}:${r.type}`}
        tableId={`route53:${zone.id}:records`}
        emptyTitle="No records"
        emptyBody="Create the first record below."
      />
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8, marginTop: 12, alignItems: 'end' }}>
        <label className="aws-label">Record name
          <input className="aws-input" data-testid="r53-name" value={form.name} onChange={set('name')} placeholder="app" />
        </label>
        <label className="aws-label">Record type
          <select className="aws-select" data-testid="r53-type" value={form.type} onChange={set('type')}>
            {TYPES.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label className="aws-label">Value
          <input className="aws-input" data-testid="r53-value" value={form.value} onChange={set('value')} placeholder="10.0.1.20" />
        </label>
        <label className="aws-label">TTL (seconds)
          <input className="aws-input" type="number" value={form.ttl} onChange={set('ttl')} />
        </label>
        <Button variant="primary" disabled={!ready} onClick={submit}>Save record</Button>
      </div>
      {error && <div className="aws-field-error">{error}</div>}
    </div>
  )
}
