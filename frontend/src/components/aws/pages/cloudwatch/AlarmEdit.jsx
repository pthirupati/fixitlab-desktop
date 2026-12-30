import { useState } from 'react'
import { useAwsStore } from '../../store/awsStore'
import { Button, Modal } from '../../ui/primitives'

const COMPARISONS = [
  ['GreaterThanThreshold', '>'], ['GreaterThanOrEqualToThreshold', '>='], ['LessThanThreshold', '<'], ['LessThanOrEqualToThreshold', '<='],
]
const QUICK_ACTIONS = [
  ['Recover this instance', 'arn:aws:automate:us-east-1:ec2:recover'],
  ['Stop this instance', 'arn:aws:automate:us-east-1:ec2:stop'],
  ['Reboot this instance', 'arn:aws:automate:us-east-1:ec2:reboot'],
]

/** Edit a CloudWatch alarm: the metric's dimensions, the condition and the actions (graded labs; server validated). */
export default function AlarmEdit({ alarm, onClose }) {
  const labCall = useAwsStore((s) => s.labCall)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [f, setF] = useState({
    metric: alarm.metric || '', namespace: alarm.namespace || 'AWS/EC2',
    dimName: Object.keys(alarm.dimensions || {})[0] || 'InstanceId', dimValue: Object.values(alarm.dimensions || {})[0] || '',
    comparison: alarm.comparison || 'GreaterThanOrEqualToThreshold', threshold: alarm.thresholdValue ?? 1,
    period: alarm.period ?? 60, evals: alarm.evaluationPeriods ?? 1, statistic: alarm.statistic || 'Maximum',
    missing: alarm.treatMissingData || 'missing', actions: (alarm.alarmActions || []).join('\n'),
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch) => setF((x) => ({ ...x, ...patch }))
  const addAction = (arn) => set({ actions: f.actions.split('\n').filter(Boolean).includes(arn) ? f.actions : [...f.actions.split('\n').filter(Boolean), arn].join('\n') })
  const save = async () => {
    setBusy(true); setError('')
    const res = await labCall('put_metric_alarm', {
      name: alarm.name, metric: f.metric, namespace: f.namespace, dimensions: f.dimValue ? { [f.dimName]: f.dimValue.trim() } : {},
      comparison: f.comparison, thresholdValue: Number(f.threshold), period: Number(f.period), evaluationPeriods: Number(f.evals),
      statistic: f.statistic, treatMissingData: f.missing, alarmActions: f.actions.split('\n').map((x) => x.trim()).filter(Boolean),
    })
    setBusy(false)
    if (!res.ok) { setError(res.error); return }
    pushFlash('success', `Alarm ${alarm.name} updated`)
    onClose()
  }
  return (
    <Modal title={`Edit alarm ${alarm.name}`} width={760} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={save} data-testid="aws-alarm-save">Save changes</Button></>}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        <div><label className="aws-label">Namespace</label><input aria-label="Namespace" className="aws-input" value={f.namespace} onChange={(e) => set({ namespace: e.target.value })} data-testid="aws-alarm-namespace" /></div>
        <div><label className="aws-label">Metric name</label><input aria-label="Metric name" className="aws-input" value={f.metric} onChange={(e) => set({ metric: e.target.value })} data-testid="aws-alarm-metric" /></div>
        <div><label className="aws-label">Dimension name</label><input aria-label="Dimension name" className="aws-input" value={f.dimName} onChange={(e) => set({ dimName: e.target.value })} data-testid="aws-alarm-dimname" /></div>
        <div><label className="aws-label">Dimension value</label><input aria-label="Dimension value" className="aws-input" value={f.dimValue} onChange={(e) => set({ dimValue: e.target.value })} data-testid="aws-alarm-dimvalue" /></div>
        <div><label className="aws-label">Statistic</label>
          <select aria-label="Statistic" className="aws-select" value={f.statistic} onChange={(e) => set({ statistic: e.target.value })}>{['Average', 'Maximum', 'Minimum', 'Sum'].map((x) => <option key={x}>{x}</option>)}</select></div>
        <div><label className="aws-label">Period (seconds)</label><input aria-label="Period (seconds)" className="aws-input" type="number" value={f.period} onChange={(e) => set({ period: e.target.value })} /></div>
        <div><label className="aws-label">Whenever the metric is...</label>
          <select aria-label="Whenever the metric is..." className="aws-select" value={f.comparison} onChange={(e) => set({ comparison: e.target.value })} data-testid="aws-alarm-comparison">
            {COMPARISONS.map(([v, l]) => <option key={v} value={v}>{l} threshold ({v})</option>)}</select></div>
        <div><label className="aws-label">Threshold</label><input aria-label="Threshold" className="aws-input" type="number" value={f.threshold} onChange={(e) => set({ threshold: e.target.value })} data-testid="aws-alarm-threshold" /></div>
        <div><label className="aws-label">Datapoints to evaluate</label><input aria-label="Datapoints to evaluate" className="aws-input" type="number" value={f.evals} onChange={(e) => set({ evals: e.target.value })} /></div>
        <div><label className="aws-label">Missing data treatment</label>
          <select aria-label="Missing data treatment" className="aws-select" value={f.missing} onChange={(e) => set({ missing: e.target.value })}>
            {['missing', 'notBreaching', 'breaching', 'ignore'].map((x) => <option key={x}>{x}</option>)}</select></div>
      </div>
      <label className="aws-label" style={{ marginTop: 12 }}>Alarm actions (one ARN per line)</label>
      <textarea aria-label="Alarm actions (one ARN per line)" className="aws-input aws-mono" style={{ minHeight: 70 }} value={f.actions} onChange={(e) => set({ actions: e.target.value })} data-testid="aws-alarm-actions" />
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 6 }}>
        {QUICK_ACTIONS.map(([label, arn]) => <Button key={arn} variant="link" onClick={() => addAction(arn)} data-testid={`aws-alarm-add-${arn.split(':').pop()}`}>+ {label}</Button>)}
      </div>
      {error && <div className="aws-field-error" data-testid="aws-alarm-error">{error}</div>}
    </Modal>
  )
}
