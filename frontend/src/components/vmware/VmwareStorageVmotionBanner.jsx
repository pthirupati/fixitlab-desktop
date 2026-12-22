/** Shown on the VM summary while a Storage vMotion ("Relocate virtual machine") task is running or stalled.
 *  Resume asks the backend for the next chunk (it refuses, with the cause, while the destination has no room);
 *  Cancel rolls the task back and removes the partial copy. */
export default function VmwareStorageVmotionBanner({ vm, onAction, acting }) {
  const job = vm?.storage_vmotion
  if (!job) return null
  const stalled = job.status === 'stalled'
  const color = stalled ? '#D9534F' : '#2D7CFF'
  return (
    <div className="vm-panel border" style={{ borderColor: color }} role="status" data-testid="vm-svmotion">
      <div className="vm-panel-header">Relocate virtual machine — {vm.name} → {job.target}</div>
      <div className="vm-panel-body space-y-2">
        <div className="vm-usage-bar h-2.5">
          <div className="vm-usage-bar-fill" style={{ width: `${job.progress}%`, background: color }} />
        </div>
        <p className="text-xs text-[#E8EDF2] m-0" data-testid="vm-svmotion-state">
          {stalled ? `Stalled at ${job.progress}%` : `Running — ${job.progress}%`}
          {job.detail ? <span className="block text-[#f5a0a0] mt-1">{job.detail}</span> : null}
        </p>
        <div className="flex gap-2">
          <button type="button" disabled={acting} className="vm-btn vm-btn-blue text-[11px]"
            onClick={() => onAction('advance_storage_vmotion', { job_id: job.job_id, step: 25 })}>Resume</button>
          <button type="button" disabled={acting} className="vm-btn vm-btn-red text-[11px]"
            onClick={() => onAction('cancel_storage_vmotion', { job_id: job.job_id })}>Cancel task</button>
        </div>
      </div>
    </div>
  )
}
