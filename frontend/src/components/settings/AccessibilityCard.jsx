import { useState } from 'react'
import { Accessibility } from 'lucide-react'
import { readA11yPrefs, saveA11yPrefs, TEXT_SIZES } from '../../utils/a11yPrefs'

export default function AccessibilityCard() {
  const [prefs, setPrefs] = useState(readA11yPrefs)
  const update = (patch) => {
    const next = { ...prefs, ...patch }
    setPrefs(next)
    saveA11yPrefs(next)
  }
  return (
    <div className="glass-card p-6 space-y-3">
      <h2 className="text-lg font-semibold text-white flex items-center gap-2 m-0">
        <Accessibility size={18} className="text-accent-cyan" /> Accessibility
      </h2>
      <label className="flex items-center justify-between gap-3 text-sm text-surface-300">
        Text size
        <select value={prefs.textSize} onChange={(e) => update({ textSize: Number(e.target.value) })} className="input-field w-auto py-1">
          {TEXT_SIZES.map((s) => <option key={s} value={s}>{s}%</option>)}
        </select>
      </label>
      <label className="flex items-center justify-between gap-3 text-sm text-surface-300">
        Reduce motion
        <input type="checkbox" checked={prefs.reduceMotion} onChange={(e) => update({ reduceMotion: e.target.checked })} />
      </label>
      <label className="flex items-center justify-between gap-3 text-sm text-surface-300">
        Higher contrast
        <input type="checkbox" checked={prefs.highContrast} onChange={(e) => update({ highContrast: e.target.checked })} />
      </label>
    </div>
  )
}
