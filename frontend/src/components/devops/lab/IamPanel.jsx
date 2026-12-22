import { useState } from 'react'
import { Btn, Card, Empty, Mono, areaCls } from './ui'

function Role({ arn, spec, act, busy }) {
  const [text, setText] = useState(null)
  const value = text ?? spec.trust_sub.join('\n')
  return (
    <Card title={<Mono>{arn}</Mono>}>
      <p className="text-xs text-slate-600 mb-1">Trust policy: this role may be assumed by GitHub OIDC tokens whose <Mono>sub</Mono> claim matches one of these patterns (<Mono>*</Mono> is a wildcard).</p>
      <textarea aria-label={`Trusted subjects of ${arn}`} data-testid="trust-editor" rows={3} className={areaCls} value={value} onChange={(e) => setText(e.target.value)} />
      <div className="mt-2"><Btn tone="primary" testId="save-trust" disabled={busy} onClick={() => act('set_role_trust', { role: arn, trust_sub: value.split('\n').map((s) => s.trim()).filter(Boolean) }, 'Trust policy saved')}>Update trust policy</Btn></div>
    </Card>
  )
}

/** The cloud account's roles that trust GitHub's OIDC provider. */
export default function IamPanel({ view, act, busy }) {
  const roles = Object.entries(view.cloud.roles)
  return (
    <div className="space-y-3 max-w-4xl" data-testid="iam-panel">
      {roles.length === 0 ? <Card><Empty>No roles.</Empty></Card> : roles.map(([arn, spec]) => <Role key={arn} arn={arn} spec={spec} act={act} busy={busy} />)}
    </div>
  )
}
