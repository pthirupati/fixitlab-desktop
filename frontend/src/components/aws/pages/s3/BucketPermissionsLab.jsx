import { useEffect, useState } from 'react'
import { useAwsStore } from '../../store/awsStore'
import { Badge, Button, SectionLabel } from '../../ui/primitives'

const PAB = [
  ['BlockPublicAcls', 'Block public access to buckets and objects granted through new access control lists (ACLs)'],
  ['IgnorePublicAcls', 'Block public access to buckets and objects granted through any access control lists (ACLs)'],
  ['BlockPublicPolicy', 'Block public access to buckets and objects granted through new public bucket or access point policies'],
  ['RestrictPublicBuckets', 'Block public and cross-account access to buckets and objects through any public bucket or access point policies'],
]
const ACTIONS = ['s3:GetObject', 's3:ListBucket', 's3:PutObject', 's3:DeleteObject']

/** Block Public Access, bucket policy editor and an access tester for graded labs (server-evaluated). */
export default function BucketPermissionsLab({ bucket }) {
  const labCall = useAwsStore((s) => s.labCall)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const pab = bucket.publicAccessBlock || {}
  const [draftPab, setDraftPab] = useState(pab)
  const [policyText, setPolicyText] = useState(bucket.bucketPolicy || '')
  const [policyError, setPolicyError] = useState('')
  const [pabError, setPabError] = useState('')
  const [who, setWho] = useState('anonymous')
  const [custom, setCustom] = useState('')
  const [action, setAction] = useState('s3:GetObject')
  const [key, setKey] = useState('')
  const [result, setResult] = useState(null)
  const [testError, setTestError] = useState('')

  // Follow the server copy when it changes (and we are not mid-edit on the same value).
  const pabKey = JSON.stringify(pab)
  useEffect(() => { setDraftPab(JSON.parse(pabKey)) }, [pabKey, bucket.name])
  useEffect(() => { setPolicyText(bucket.bucketPolicy || '') }, [bucket.bucketPolicy, bucket.name])

  const savePab = async () => {
    setPabError('')
    const res = await labCall('put_public_access_block', { bucket: bucket.name, ...Object.fromEntries(PAB.map(([k]) => [k, Boolean(draftPab[k])])) })
    if (res.ok) pushFlash('success', 'Block public access settings updated')
    else setPabError(res.error)
  }
  const savePolicy = async () => {
    setPolicyError('')
    let doc
    try { doc = JSON.parse(policyText) } catch { setPolicyError('The policy must be valid JSON.'); return }
    const res = await labCall('put_bucket_policy', { bucket: bucket.name, policy: doc })
    if (res.ok) pushFlash('success', 'Bucket policy saved')
    else setPolicyError(res.error)
  }
  const deletePolicy = async () => {
    setPolicyError('')
    const res = await labCall('delete_bucket_policy', { bucket: bucket.name })
    if (res.ok) pushFlash('success', 'Bucket policy deleted')
    else setPolicyError(res.error)
  }
  const test = async () => {
    setTestError('')
    const principal = who === 'anonymous' ? 'anonymous' : custom.trim()
    if (!principal) { setTestError('Enter the caller ARN, e.g. arn:aws:iam::210987654321:role/analytics-reader'); return }
    const res = await labCall('simulate_s3_access', { bucket: bucket.name, principal, action, key: key.trim() || undefined })
    if (res.ok) setResult(res.data.result)
    else setTestError(res.error)
  }
  const dirty = PAB.some(([k]) => Boolean(draftPab[k]) !== Boolean(pab[k]))

  return (
    <div style={{ display: 'grid', gap: 12 }} data-testid="aws-bucket-permissions">
      <div className="aws-card">
        <SectionLabel>Block public access (bucket settings)</SectionLabel>
        <div className="aws-hint" style={{ margin: '6px 0 10px' }}>
          Overall status: <Badge state={PAB.every(([k]) => pab[k]) ? 'running' : 'pending'}>{bucket.publicAccess}</Badge>
        </div>
        {PAB.map(([k, label]) => (
          <label key={k} style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 8 }}>
            <input type="checkbox" checked={Boolean(draftPab[k])} data-testid={`aws-pab-${k}`}
              onChange={(e) => setDraftPab((d) => ({ ...d, [k]: e.target.checked }))} />
            <span><strong>{k}</strong><div className="aws-hint">{label}</div></span>
          </label>
        ))}
        {pabError && <div className="aws-field-error" data-testid="aws-pab-error">{pabError}</div>}
        <Button variant="primary" disabled={!dirty} onClick={savePab} data-testid="aws-pab-save">Save changes</Button>
      </div>

      <div className="aws-card">
        <SectionLabel>Bucket policy</SectionLabel>
        <div className="aws-hint" style={{ margin: '6px 0 10px' }}>
          JSON policy attached to the bucket. Statements need a Principal, and Resource must be this bucket's ARN (arn:aws:s3:::{bucket.name}) or an object ARN under it.
        </div>
        <textarea aria-label="Bucket policy" className="aws-input aws-mono" style={{ minHeight: 240, lineHeight: 1.5 }} value={policyText}
          placeholder="// No bucket policy configured" onChange={(e) => setPolicyText(e.target.value)} data-testid="aws-policy-text" />
        {policyError && <div className="aws-field-error" data-testid="aws-policy-error">{policyError}</div>}
        <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
          <Button variant="primary" onClick={savePolicy} data-testid="aws-policy-save">Save policy</Button>
          <Button onClick={deletePolicy} disabled={!bucket.bucketPolicy} data-testid="aws-policy-delete">Delete policy</Button>
        </div>
      </div>

      <div className="aws-card" data-testid="aws-access-tester">
        <SectionLabel>Access tester</SectionLabel>
        <div className="aws-hint" style={{ margin: '6px 0 10px' }}>
          Evaluates one request against this bucket's policy and Block Public Access. For another account's principal, that account's own IAM policy is assumed to allow the call.
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div><label className="aws-label">Caller</label>
            <select aria-label="Caller" className="aws-select" value={who} onChange={(e) => setWho(e.target.value)} data-testid="aws-test-who">
              <option value="anonymous">Anonymous (the public internet)</option>
              <option value="arn">An IAM principal (ARN)</option>
            </select></div>
          {who === 'arn' && (
            <div><label className="aws-label">Principal ARN</label>
              <input aria-label="Principal ARN" className="aws-input" style={{ width: 360 }} value={custom} onChange={(e) => setCustom(e.target.value)} data-testid="aws-test-arn" /></div>
          )}
          <div><label className="aws-label">Action</label>
            <select aria-label="Action" className="aws-select" value={action} onChange={(e) => setAction(e.target.value)} data-testid="aws-test-action">
              {ACTIONS.map((a) => <option key={a} value={a}>{a}</option>)}
            </select></div>
          <div><label className="aws-label">Object key</label>
            <input aria-label="Object key" className="aws-input" style={{ width: 240 }} placeholder="index.html" value={key} onChange={(e) => setKey(e.target.value)} data-testid="aws-test-key" /></div>
          <Button variant="primary" onClick={test} data-testid="aws-test-run">Test access</Button>
        </div>
        {testError && <div className="aws-field-error">{testError}</div>}
        {result && (
          <div style={{ marginTop: 12 }} data-testid="aws-test-result">
            <Badge state={result.allowed ? 'running' : 'stopped'}>{result.allowed ? 'Allowed' : 'Denied'}</Badge>{' '}
            <span className="aws-mono">{result.decision}</span>
            <ul style={{ margin: '8px 0 0 18px' }}>{(result.reasons || []).map((r, i) => <li key={i}>{r}</li>)}</ul>
          </div>
        )}
      </div>
    </div>
  )
}
