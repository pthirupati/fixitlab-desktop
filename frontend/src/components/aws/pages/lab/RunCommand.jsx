import { useState } from 'react'
import { useAwsStore } from '../../store/awsStore'
import { Button } from '../../ui/primitives'

const EXAMPLES = ['lsblk', 'df -h', 'curl -sI https://api.partner.example', 'nc -zv orders-db.c9akciq32xze.us-east-1.rds.amazonaws.com 5432']

/** Systems Manager Run Command for one instance (graded labs). The command runs on the lab's guest model. */
export default function RunCommand({ instance }) {
  const labCall = useAwsStore((s) => s.labCall)
  const log = (useAwsStore((s) => s.labExtras)?.ssmLog || []).filter((x) => x.instance === instance.id)
  const [command, setCommand] = useState('')
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState(null)

  const run = async (text) => {
    const cmd = (text ?? command).trim()
    if (!cmd) return
    setBusy(true)
    const res = await labCall('ssm_run_command', { instance_id: instance.id, command: cmd })
    setBusy(false)
    setLast({ cmd, ...(res.ok ? { output: res.data.output, status: res.data.status, code: res.data.responseCode } : { error: res.error }) })
  }

  return (
    <div className="aws-card" data-testid="aws-run-command">
      <div className="aws-section-label">Run command (Systems Manager)</div>
      <div className="aws-hint" style={{ margin: '6px 0 10px' }}>
        Runs a shell command on {instance.name || instance.id} through SSM Run Command, with no SSH. The instance needs a running state and an
        instance profile with AmazonSSMManagedInstanceCore. This lab shell understands lsblk, df, growpart, xfs_growfs, resize2fs, nc, curl and pg_isready.
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <input className="aws-input" style={{ flex: 1, fontFamily: 'var(--aws-font-mono)' }} placeholder="sudo growpart /dev/nvme1n1 1" value={command}
          aria-label="Command" data-testid="aws-run-command-input"
          onChange={(e) => setCommand(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') run() }} />
        <Button variant="primary" loading={busy} onClick={() => run()} data-testid="aws-run-command-run">Run</Button>
      </div>
      <div style={{ marginTop: 8, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {EXAMPLES.map((e) => <Button key={e} variant="link" onClick={() => setCommand(e)}>{e.length > 38 ? `${e.slice(0, 36)}…` : e}</Button>)}
      </div>
      {last && (
        <pre className="aws-mono" data-testid="aws-run-command-output"
          style={{ marginTop: 12, background: '#111827', color: last.error ? '#fecaca' : '#d1fae5', borderRadius: 4, padding: 14, minHeight: 80, overflowX: 'auto', whiteSpace: 'pre-wrap' }}>
          {`$ ${last.cmd}\n${last.error ? `Error: ${last.error}` : `${last.output || ''}[${last.status}, exit ${last.code}]`}`}
        </pre>
      )}
      {log.length > 0 && (
        <div className="aws-hint" style={{ marginTop: 10 }}>Command history: {log.slice(-5).map((x) => x.command).join('  |  ')}</div>
      )}
    </div>
  )
}
