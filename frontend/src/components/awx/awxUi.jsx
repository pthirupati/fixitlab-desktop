/* Small form helpers shared by the graded AWX console pages. */

export const inputCls = 'w-full mt-1 border border-slate-300 rounded px-2 py-1.5 text-sm bg-white text-slate-900'
export const btnGhost = 'px-2 py-1 border border-slate-300 rounded text-xs hover:bg-slate-50 disabled:opacity-50'

export const toYaml = (obj) => Object.entries(obj || {}).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join('\n')

export function Field({ label, children, hint }) {
  return (
    <label className="block text-sm mb-3">
      <span className="text-slate-700">{label}</span>
      {children}
      {hint && <span className="block text-[11px] text-slate-500 mt-0.5">{hint}</span>}
    </label>
  )
}

export function Check({ label, checked, onChange, testId }) {
  return (
    <label className="flex items-center gap-2 text-sm mb-1">
      <input type="checkbox" className="!w-4 !h-4 shrink-0 !p-0" style={{ appearance: 'auto', colorScheme: 'light', accentColor: '#EE0000' }} checked={!!checked} onChange={(e) => onChange(e.target.checked)} data-testid={testId} /> {label}
    </label>
  )
}

export const Footer = ({ onCancel, onSave, busy, label = 'Save', testId }) => (
  <>
    <button type="button" className="text-sm px-3" onClick={onCancel}>Cancel</button>
    <button type="button" className="awx-btn-launch" disabled={busy} onClick={onSave} data-testid={testId}>{label}</button>
  </>
)
