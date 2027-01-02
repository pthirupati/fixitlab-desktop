import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useAwsStore, ACCOUNT } from '../../store/awsStore'
import { Badge, Breadcrumb, Button, EmptyState, IDCopy, SectionLabel } from '../../ui/primitives'
import { BASE } from '../../layout/serviceNav'

// Names of the AWS managed policies the lab account can attach (the engine knows their documents).
const MANAGED = ['AdministratorAccess', 'PowerUserAccess', 'ReadOnlyAccess', 'AmazonS3ReadOnlyAccess', 'AmazonSSMManagedInstanceCore', 'AWSLambdaBasicExecutionRole', 'CloudWatchAgentServerPolicy']

function Shell({ crumbs, title, badge, children }) {
  return (
    <div>
      <Breadcrumb items={crumbs} />
      <div className="aws-page" style={{ paddingTop: 0 }}>
        <h1 style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>{title} {badge}</h1>
        {children}
      </div>
    </div>
  )
}

function PolicyAttachments({ kind, name, policies, attachable }) {
  const labCall = useAwsStore((s) => s.labCall)
  const labGraded = useAwsStore((s) => s.labGraded)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const customer = useAwsStore((s) => s.iamPolicies) || []
  const [pick, setPick] = useState('')
  const options = [...customer.map((p) => p.name), ...MANAGED].filter((n, i, a) => a.indexOf(n) === i && !policies.includes(n))
  const attach = async () => {
    const res = await labCall(`attach_${kind}_policy`, { name, policy: pick })
    if (res.ok) { pushFlash('success', `Attached ${pick}`); setPick('') }
  }
  const detach = async (policy) => {
    const res = await labCall(`detach_${kind}_policy`, { name, policy })
    if (res.ok) pushFlash('success', `Detached ${policy}`)
  }
  return (
    <div className="aws-card" style={{ marginBottom: 16 }} data-testid={`aws-${kind}-policies`}>
      <SectionLabel>Permissions policies ({policies.length})</SectionLabel>
      <table className="aws-table" style={{ marginTop: 8 }}>
        <thead><tr><th>Policy name</th><th>Type</th><th /></tr></thead>
        <tbody>
          {policies.map((p) => (
            <tr key={p} data-testid={`aws-${kind}-policy-${p}`}>
              <td>{p}</td>
              <td>{customer.some((c) => c.name === p) ? 'Customer managed' : 'AWS managed'}</td>
              <td>{labGraded && <Button variant="link" onClick={() => detach(p)}>Detach</Button>}</td>
            </tr>
          ))}
          {!policies.length && <tr><td colSpan={3} className="aws-hint">No managed policies attached.</td></tr>}
        </tbody>
      </table>
      {labGraded && attachable !== false && (
        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
          <select aria-label={`Policy to attach to this ${kind}`} className="aws-select" style={{ minWidth: 280 }} value={pick} onChange={(e) => setPick(e.target.value)} data-testid={`aws-${kind}-attach-select`}>
            <option value="">Attach a policy...</option>
            {options.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <Button disabled={!pick} onClick={attach} data-testid={`aws-${kind}-attach`}>Attach policy</Button>
        </div>
      )}
    </div>
  )
}

export function UserDetail() {
  const { name } = useParams()
  const navigate = useNavigate()
  const user = useAwsStore((s) => (s.iamUsers || []).find((u) => u.name === name))
  const groups = useAwsStore((s) => s.iamGroups) || []
  if (!user) return <div className="aws-page"><EmptyState title="User not found" action={<Button onClick={() => navigate(`${BASE}/iam/users`)}>Back to users</Button>} /></div>
  const viaGroup = groups.filter((g) => (user.groups || []).includes(g.name))
  return (
    <Shell crumbs={[{ label: 'IAM', onClick: () => navigate(`${BASE}/iam/home`) }, { label: 'Users', onClick: () => navigate(`${BASE}/iam/users`) }, { label: user.name }]} title={user.name}>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <div className="aws-kv"><span className="k">ARN</span><span className="v"><IDCopy value={`arn:aws:iam::${ACCOUNT}:user/${user.name}`} /></span></div>
        <div className="aws-kv"><span className="k">Groups</span><span className="v">{(user.groups || []).join(', ') || 'None'}</span></div>
      </div>
      <PolicyAttachments kind="user" name={user.name} policies={user.policies || []} />
      {viaGroup.map((g) => (
        <div key={g.name} className="aws-card" style={{ marginBottom: 16 }}>
          <SectionLabel>Inherited from group {g.name}</SectionLabel>
          <div style={{ marginTop: 8 }}>{(g.policies || []).join(', ') || 'No policies'}</div>
          <Button variant="link" onClick={() => navigate(`${BASE}/iam/groups/${g.name}`)}>Open group {g.name}</Button>
        </div>
      ))}
    </Shell>
  )
}

export function GroupDetail() {
  const { name } = useParams()
  const navigate = useNavigate()
  const group = useAwsStore((s) => (s.iamGroups || []).find((g) => g.name === name))
  if (!group) return <div className="aws-page"><EmptyState title="Group not found" action={<Button onClick={() => navigate(`${BASE}/iam/groups`)}>Back to groups</Button>} /></div>
  return (
    <Shell crumbs={[{ label: 'IAM', onClick: () => navigate(`${BASE}/iam/home`) }, { label: 'User groups', onClick: () => navigate(`${BASE}/iam/groups`) }, { label: group.name }]} title={group.name}>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <div className="aws-kv"><span className="k">Users</span><span className="v">{(group.users || []).join(', ') || 'None'}</span></div>
      </div>
      <PolicyAttachments kind="group" name={group.name} policies={group.policies || []} />
    </Shell>
  )
}

export function RoleDetail() {
  const { name } = useParams()
  const navigate = useNavigate()
  const role = useAwsStore((s) => (s.iamRoles || []).find((r) => r.name === name))
  const labCall = useAwsStore((s) => s.labCall)
  const labGraded = useAwsStore((s) => s.labGraded)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [trust, setTrust] = useState('')
  const [trustError, setTrustError] = useState('')
  const [inlineName, setInlineName] = useState('')
  const [inlineDoc, setInlineDoc] = useState('{\n  "Version": "2012-10-17",\n  "Statement": [\n    {\n      "Effect": "Allow",\n      "Action": "s3:GetObject",\n      "Resource": "arn:aws:s3:::BUCKET/PREFIX/*"\n    }\n  ]\n}')
  const [inlineError, setInlineError] = useState('')
  const trustKey = JSON.stringify(role?.trust_policy || null)
  useEffect(() => {
    if (!role) return
    setTrust(JSON.stringify(role.trust_policy || { Version: '2012-10-17', Statement: [{ Effect: 'Allow', Principal: { Service: role.trustedEntity }, Action: 'sts:AssumeRole' }] }, null, 2))
  }, [trustKey, role?.name]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!role) return <div className="aws-page"><EmptyState title="Role not found" action={<Button onClick={() => navigate(`${BASE}/iam/roles`)}>Back to roles</Button>} /></div>

  const saveTrust = async () => {
    setTrustError('')
    let doc
    try { doc = JSON.parse(trust) } catch { setTrustError('The trust policy must be valid JSON.'); return }
    const res = await labCall('update_assume_role_policy', { role: role.name, policy: doc })
    if (res.ok) pushFlash('success', `Updated the trust policy of ${role.name}`)
    else setTrustError(res.error)
  }
  const saveInline = async () => {
    setInlineError('')
    let doc
    try { doc = JSON.parse(inlineDoc) } catch { setInlineError('The policy must be valid JSON.'); return }
    const res = await labCall('put_role_policy', { role: role.name, name: inlineName.trim(), document: doc })
    if (res.ok) { pushFlash('success', `Saved inline policy ${inlineName}`); setInlineName('') } else setInlineError(res.error)
  }
  const inline = role.inlinePolicies || {}
  return (
    <Shell crumbs={[{ label: 'IAM', onClick: () => navigate(`${BASE}/iam/home`) }, { label: 'Roles', onClick: () => navigate(`${BASE}/iam/roles`) }, { label: role.name }]} title={role.name}>
      <div className="aws-card" style={{ marginBottom: 16 }}>
        <div className="aws-kv"><span className="k">ARN</span><span className="v"><IDCopy value={`arn:aws:iam::${ACCOUNT}:role/${role.name}`} /></span></div>
        <div className="aws-kv"><span className="k">Trusted entity</span><span className="v" data-testid="aws-role-trusted">{role.trustedEntity}</span></div>
      </div>
      <PolicyAttachments kind="role" name={role.name} policies={role.policies || []} />
      <div className="aws-card" style={{ marginBottom: 16 }} data-testid="aws-role-inline">
        <SectionLabel>Inline policies ({Object.keys(inline).length})</SectionLabel>
        {Object.entries(inline).map(([n, doc]) => (
          <details key={n} style={{ marginTop: 8 }}>
            <summary>{n}</summary>
            <pre className="aws-mono" style={{ background: 'var(--aws-page-bg)', padding: 10, borderRadius: 4, overflowX: 'auto' }}>{JSON.stringify(doc, null, 2)}</pre>
          </details>
        ))}
        {!Object.keys(inline).length && <div className="aws-hint" style={{ marginTop: 6 }}>No inline policies.</div>}
        {labGraded && (
          <div style={{ marginTop: 12 }}>
            <label className="aws-label">New inline policy name</label>
            <input aria-label="New inline policy name" className="aws-input" value={inlineName} onChange={(e) => setInlineName(e.target.value)} placeholder="archive-write" data-testid="aws-inline-name" />
            <label className="aws-label" style={{ marginTop: 8 }}>Policy document</label>
            <textarea aria-label="Policy document" className="aws-input aws-mono" style={{ minHeight: 190, lineHeight: 1.5 }} value={inlineDoc} onChange={(e) => setInlineDoc(e.target.value)} data-testid="aws-inline-doc" />
            {inlineError && <div className="aws-field-error" data-testid="aws-inline-error">{inlineError}</div>}
            <Button variant="primary" style={{ marginTop: 8 }} disabled={!inlineName.trim()} onClick={saveInline} data-testid="aws-inline-save">Save inline policy</Button>
          </div>
        )}
      </div>
      <div className="aws-card" data-testid="aws-role-trust">
        <SectionLabel>Trust relationships</SectionLabel>
        <div className="aws-hint" style={{ margin: '6px 0 8px' }}>Who may assume this role. A Lambda function can only use a role whose trust policy names lambda.amazonaws.com; an EC2 instance profile needs ec2.amazonaws.com.</div>
        <textarea aria-label="Trust policy" className="aws-input aws-mono" style={{ minHeight: 190, lineHeight: 1.5 }} value={trust} onChange={(e) => setTrust(e.target.value)} readOnly={!labGraded} data-testid="aws-trust-text" />
        {trustError && <div className="aws-field-error" data-testid="aws-trust-error">{trustError}</div>}
        {labGraded && <Button variant="primary" style={{ marginTop: 8 }} onClick={saveTrust} data-testid="aws-trust-save">Update policy</Button>}
      </div>
    </Shell>
  )
}

export function PolicySimulator() {
  const users = useAwsStore((s) => s.iamUsers) || []
  const roles = useAwsStore((s) => s.iamRoles) || []
  const instances = useAwsStore((s) => s.instances) || []
  const labCall = useAwsStore((s) => s.labCall)
  const history = useAwsStore((s) => s.labExtras)?.policySimulations || []
  const [principal, setPrincipal] = useState('')
  const [action, setAction] = useState('ec2:StartInstances')
  const [resource, setResource] = useState('')
  const [region, setRegion] = useState('us-east-1')
  const [out, setOut] = useState(null)
  const [error, setError] = useState('')
  const run = async () => {
    setError('')
    const res = await labCall('simulate_principal_policy', { principal, action: action.trim(), resource: resource.trim() || '*', context: { 'aws:RequestedRegion': region } })
    if (res.ok) setOut({ ...res.data.result, resource: res.data.resource })
    else setError(res.error)
  }
  return (
    <Shell crumbs={[{ label: 'IAM', onClick: undefined }, { label: 'Policy tester' }]} title="IAM Policy Tester">
      <div className="aws-card" style={{ marginBottom: 16 }} data-testid="aws-sim-form">
        <div className="aws-hint" style={{ marginBottom: 10 }}>
          Evaluates every identity policy that applies to a user or role (directly attached, through groups, and inline) for one action on one resource.
          An explicit Deny always wins over any Allow; with no matching Allow the answer is an implicit deny.
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div><label className="aws-label">User or role</label>
            <select aria-label="User or role" className="aws-select" style={{ minWidth: 220 }} value={principal} onChange={(e) => setPrincipal(e.target.value)} data-testid="aws-sim-principal">
              <option value="">Select</option>
              {users.map((u) => <option key={u.name} value={u.name}>User: {u.name}</option>)}
              {roles.map((r) => <option key={r.name} value={r.name}>Role: {r.name}</option>)}
            </select></div>
          <div><label className="aws-label">Action</label>
            <input aria-label="Action" className="aws-input" style={{ width: 200 }} value={action} onChange={(e) => setAction(e.target.value)} data-testid="aws-sim-action" /></div>
          <div><label className="aws-label">Resource (ARN, instance name or ID)</label>
            <input aria-label="Resource (ARN, instance name or ID)" className="aws-input" style={{ width: 320 }} list="aws-sim-resources" value={resource} onChange={(e) => setResource(e.target.value)} data-testid="aws-sim-resource" />
            <datalist id="aws-sim-resources">{instances.map((i) => <option key={i.id} value={i.name || i.id}>{i.id}</option>)}</datalist></div>
          <div><label className="aws-label">Region</label>
            <select aria-label="Region" className="aws-select" value={region} onChange={(e) => setRegion(e.target.value)} data-testid="aws-sim-region">
              <option>us-east-1</option><option>us-west-2</option><option>eu-west-1</option></select></div>
          <Button variant="primary" disabled={!principal || !action} onClick={run} data-testid="aws-sim-run">Run policy check</Button>
        </div>
        {error && <div className="aws-field-error" data-testid="aws-sim-error">{error}</div>}
      </div>
      {out && (
        <div className="aws-card" style={{ marginBottom: 16 }} data-testid="aws-sim-result">
          <Badge state={out.allowed ? 'running' : 'stopped'}>{out.decision === 'explicitDeny' ? 'Denied: explicit deny' : out.allowed ? 'Allowed' : 'Denied: implicitly (no matching allow)'}</Badge>
          <div className="aws-hint" style={{ margin: '8px 0' }}>{out.resource}</div>
          {out.matched?.length > 0 && (
            <table className="aws-table">
              <thead><tr><th>Matched statement</th><th>Policy</th></tr></thead>
              <tbody>{out.matched.map((m, i) => <tr key={i}><td className="aws-mono">{m.statement}</td><td>{m.policy}</td></tr>)}</tbody>
            </table>
          )}
        </div>
      )}
      {history.length > 0 && (
        <div className="aws-card">
          <SectionLabel>Earlier policy checks</SectionLabel>
          <table className="aws-table" style={{ marginTop: 6 }}>
            <thead><tr><th>Principal</th><th>Action</th><th>Decision</th></tr></thead>
            <tbody>{[...history].reverse().slice(0, 8).map((h, i) => <tr key={i}><td>{h.principal}</td><td>{h.action}</td><td>{h.decision}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </Shell>
  )
}
