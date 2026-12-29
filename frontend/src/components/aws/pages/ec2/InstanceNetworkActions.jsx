import { useCallback, useEffect, useState } from 'react'
import { awsSimApi } from '../../../../api/awsSim'
import { useAwsStore } from '../../store/awsStore'
import MachineNetworkActions from '../../../sim/MachineNetworkActions'

/** Extra network interfaces and root volume replacement of one instance, as the lab's AWS account has it. */
export default function InstanceNetworkActions({ instanceId }) {
  const sessionId = useAwsStore((s) => s.labSessionId)
  const pushFlash = useAwsStore((s) => s.pushFlash)
  const [state, setState] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    if (sessionId) awsSimApi.getState(sessionId).then((d) => setState(d?.state || null)).catch(() => {})
  }, [sessionId])
  useEffect(() => { load() }, [load])

  const instance = (state?.instances || []).find((i) => i.id === instanceId)
  if (!instance) return null

  const run = async (action, payload) => {
    setBusy(true)
    try {
      const res = await awsSimApi.applyAction(sessionId, action, payload)
      pushFlash?.({ type: res?.ok === false ? 'error' : 'success', content: res?.message || res?.error })
    } catch (e) {
      pushFlash?.({ type: 'error', content: e?.response?.data?.error || 'The request failed' })
    }
    setBusy(false)
    load()
  }

  return (
    <div className="aws-card">
      <MachineNetworkActions machineKey="instance_id" snapshotKey="snapshot_id" detachKey="interface_id" busy={busy}
        restore="replace_root_volume" attach="attach_network_interface" detach="detach_network_interface"
        machines={[{ value: instance.id, nics: instance.extra_nics }]}
        snapshots={(state.snapshots || []).filter((s) => s.volumeId === instance.rootVolume).map((s) => ({ value: s.id }))}
        onRun={run} />
    </div>
  )
}
