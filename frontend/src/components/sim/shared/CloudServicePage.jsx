import { useState } from 'react'
import SimDataTable from './SimDataTable'

/* A cloud service page driven by a description: its tables, row actions and create forms. Every control sends the same
   command words the terminal would (`svc_cli`), and the command and its answer stay on screen. */

const field = 'block mt-1 border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900'
const button = 'border border-slate-300 rounded px-2 py-1 text-xs bg-white text-slate-900 hover:bg-slate-50 disabled:opacity-50'
const quote = (t) => (/^[\w@%+=:,./-]+$/.test(t) ? t : `'${t.replace(/'/g, `'\\''`)}'`)

function Form({ form, busy, onSend }) {
  const [values, setValues] = useState(() => Object.fromEntries(form.fields.map((f) => [f.name, f.value ?? f.options?.[0] ?? ''])))
  return (
    <form className="flex flex-wrap items-end gap-2 text-xs" aria-label={form.title}
      onSubmit={(e) => { e.preventDefault(); onSend(form.tokens(values)) }}>
      {form.fields.map((f) => (
        <label key={f.name}>{f.label}
          {f.options ? (
            <select className={field} value={values[f.name]} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}>
              {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : (
            <input className={field} value={values[f.name]} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
          )}
        </label>
      ))}
      <button type="submit" className={button} disabled={busy}>{form.title}</button>
    </form>
  )
}

export default function CloudServicePage({ page, tool, api, sessionId, busy, run }) {
  const [last, setLast] = useState(null)
  const send = async (tokens) => {
    const binary = page.binary || tool
    const out = await run(async () => {
      try {
        return await api.action(sessionId, 'svc_cli', { binary, tokens })
      } catch (e) {
        return e?.response?.data || { ok: false, error: 'Request failed' }
      }
    })
    if (out) setLast({ line: [binary, ...tokens].map(quote).join(' '), ok: out.ok !== false, text: out.stdout || out.stderr || out.error || '' })
  }
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">{page.title}</h2>
        {page.intro && <p className="text-xs text-slate-500">{page.intro}</p>}
      </div>
      {last && (
        <div role="status" aria-label="Last command" className="border rounded p-2 bg-slate-50 text-slate-800 text-xs">
          <div className="font-mono">$ {last.line}</div>
          <pre className={`whitespace-pre-wrap mt-1 ${last.ok ? '' : 'text-red-700'}`}>{last.text}</pre>
        </div>
      )}
      {(page.tables || []).map((table) => (
        <section key={table.title} aria-label={table.title} className="space-y-1">
          <h3 className="font-semibold text-sm">{table.title}</h3>
          <SimDataTable
            columns={[
              ...table.columns.map(([key, label]) => ({
                key, label, render: (r) => (Array.isArray(r[key]) ? r[key].join(', ') : String(r[key] ?? '')),
              })),
              ...(table.actions?.length ? [{
                key: '_actions', label: 'Actions', render: (r) => (
                  <div className="flex flex-wrap gap-1">
                    {table.actions.filter((a) => !a.show || a.show(r)).map((a) => (
                      <button key={a.label} type="button" className={button} disabled={busy} aria-label={`${a.label} ${r.label}`}
                        onClick={(e) => { e.stopPropagation(); send(a.tokens(r)) }}>{a.label}</button>
                    ))}
                  </div>
                ),
              }] : []),
            ]}
            searchKeys={table.columns.map(([key]) => key)}
            rows={table.rows.map((r, i) => ({ ...r, label: r.name || r.displayName || r.id || r.dataset_id, id: r.id || `${r.name || r.dataset_id}-${i}` }))}
            emptyMessage="Nothing here yet"
          />
        </section>
      ))}
      {(page.forms || []).map((form) => <Form key={form.title} form={form} busy={busy} onSend={send} />)}
    </div>
  )
}
