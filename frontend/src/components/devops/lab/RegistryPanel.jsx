import { useState } from 'react'
import { Ban, Copy, KeyRound, PackagePlus } from 'lucide-react'
import { Btn, Card, Empty, Field, Mono, Pill, inputCls } from './ui'

/** Container registry: image tags and the access tokens CI uses to push. */
export default function RegistryPanel({ view, act, busy }) {
  const tokens = view.tokens
  const users = [...new Map(tokens.map((t) => [`${t.host}|${t.user}`, t])).values()]
  const [target, setTarget] = useState('')
  const [name, setName] = useState('')
  const pick = users.find((u) => `${u.host}|${u.user}` === target) || users[0]
  const reveal = view.reveal
  return (
    <div className="space-y-3 max-w-4xl" data-testid="registry-panel">
      <Card title="Repositories and tags">
        {Object.keys(view.registry).length === 0 ? <Empty>No repositories.</Empty> : Object.entries(view.registry).map(([image, tags]) => (
          <div key={image} className="mb-3">
            <h3 className="text-xs font-semibold"><Mono>{image}</Mono></h3>
            {tags.length === 0 ? <Empty>No tags pushed yet.</Empty> : (
              <table className="w-full text-xs mt-1" data-testid="tag-table">
                <thead><tr className="text-left text-slate-500"><th className="py-1">Tag</th><th>Digest</th><th>Built from</th></tr></thead>
                <tbody>{tags.map((t) => <tr key={t.tag} className="border-t" style={{ borderColor: '#eaeef2' }}><td className="py-1"><Mono>{t.tag}</Mono></td><td><Mono>{t.digest}</Mono></td><td><Mono>{t.built_from}</Mono></td></tr>)}</tbody>
              </table>
            )}
          </div>
        ))}
      </Card>
      {tokens.length > 0 && (
        <Card title={<span className="inline-flex items-center gap-1.5"><KeyRound size={14} /> Access tokens</span>}>
          <table className="w-full text-xs mb-3" data-testid="token-table">
            <thead><tr className="text-left text-slate-500"><th className="py-1">Name</th><th>User</th><th>Registry</th><th>State</th><th /></tr></thead>
            <tbody>
              {tokens.map((t) => (
                <tr key={t.id} className="border-t" style={{ borderColor: '#eaeef2' }}>
                  <td className="py-1.5"><Mono>{t.name}</Mono> <span className="text-slate-400">({t.id})</span></td><td>{t.user}</td><td>{t.host}</td>
                  <td><Pill tone={t.active ? 'green' : 'slate'}>{t.active ? 'active' : 'revoked'}</Pill></td>
                  <td className="text-right"><Btn tone="danger" testId={`revoke-${t.id}`} disabled={busy || !t.active} onClick={() => act('revoke_token', { id: t.id }, 'Token revoked')}><Ban size={12} /> Revoke</Btn></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="grid grid-cols-1 md:grid-cols-[2fr_1fr_auto] gap-2 items-end">
            <Field label="Create a token for">
              <select aria-label="Token owner" className={inputCls} value={pick ? `${pick.host}|${pick.user}` : ''} onChange={(e) => setTarget(e.target.value)}>
                {users.map((u) => <option key={`${u.host}|${u.user}`} value={`${u.host}|${u.user}`}>{u.user} @ {u.host}</option>)}
              </select>
            </Field>
            <Field label="Token name"><input aria-label="Token name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="ci-push-2" /></Field>
            <Btn tone="primary" testId="issue-token" disabled={busy || !pick} onClick={() => act('issue_token', { host: pick.host, user: pick.user, name }, 'Token created')}><PackagePlus size={12} /> Create token</Btn>
          </div>
          {reveal && (
            <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-2 text-xs" role="status" data-testid="token-reveal">
              <p className="font-semibold text-amber-900">New token {reveal.name}: copy it now, it is shown only once.</p>
              <div className="mt-1 flex items-center gap-2"><Mono className="break-all select-all" >{reveal.value}</Mono>
                <Btn onClick={() => navigator.clipboard?.writeText(reveal.value)}><Copy size={12} /> Copy</Btn></div>
            </div>
          )}
        </Card>
      )}
    </div>
  )
}
