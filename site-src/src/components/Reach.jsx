import { useState } from 'react'
import { num, useJson } from '../lib'

const regions = typeof Intl.DisplayNames === 'function' ? new Intl.DisplayNames(['en'], { type: 'region' }) : null
const countryName = (code) => { try { return regions?.of(code) || code } catch { return code } }
const TOP = 10

// Country colour by number of downloads, lowest first.
const LEVELS = [
  { min: 0, label: 'No downloads yet', color: '#1f4a47' },
  { min: 1, label: 'A few downloads (1-9)', color: '#ffc078' },
  { min: 10, label: 'A steady stream (10-99)', color: '#ff7a1a' },
  { min: 100, label: 'A hotspot (100+)', color: '#d9480f' },
]
const level = (n) => LEVELS.reduce((found, l) => (n >= l.min ? l : found), LEVELS[0])
const squares = (cells, step) => {
  const size = step - 1.4
  let d = ''
  for (let i = 0; i + 1 < cells.length; i += 2) d += `M${+(cells[i] * step).toFixed(1)} ${+(cells[i + 1] * step).toFixed(1)}h${size}v${size}h-${size}z`
  return d
}

/** Where downloads started. Only totals recorded by /api/download are shown; nothing is estimated. */
export default function Reach() {
  const map = useJson('/map/world.json')
  const reach = useJson('/api/reach', undefined)
  const [all, setAll] = useState(false)
  const countries = reach?.countries || {}
  const rows = Object.entries(countries).sort((a, b) => b[1] - a[1] || countryName(a[0]).localeCompare(countryName(b[0])))
  const counted = rows.reduce((sum, [, n]) => sum + n, 0)

  let summary = 'Where FixItLab is being downloaded from.'
  if (rows.length) summary = `Downloaded ${num(counted)} ${counted === 1 ? 'time' : 'times'} across ${num(rows.length)} ${rows.length === 1 ? 'country' : 'countries'}${reach.since ? ` since ${reach.since}` : ''}.`

  let status = null
  if (reach === undefined) status = 'Loading country data…'
  else if (!reach || !reach.configured) status = 'Country counting is not switched on yet.'
  else if (!rows.length) status = 'No download has been recorded yet.'

  return (
    <section id="reach" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner max-w-[1100px]">
        <div className="text-center max-w-[640px] mx-auto mb-8">
          <h2 className="fx-home-title">Global reach</h2>
          <p className="fx-home-sub mx-auto">{summary}</p>
        </div>
        <div className="rounded-2xl p-3 sm:p-6" style={{ background: 'rgba(255,255,255,.02)', border: '1px solid rgba(255,255,255,.08)' }}>
          {map ? (
            <svg viewBox={`0 0 ${map.width} ${map.height}`} className="block w-full h-auto" role="img"
              aria-label={rows.length ? `World map coloured by downloads in ${rows.length} countries, listed below` : 'World map with no downloads shown yet'}>
              {Object.entries(map.dots).map(([code, cells]) => {
                const n = countries[code] || 0
                return (
                  <path key={code} d={squares(cells, map.step)} fill={level(n).color}>
                    {code !== '--' && <title>{n ? `${countryName(code)}: ${num(n)}` : `${countryName(code)}: no downloads yet`}</title>}
                  </path>
                )
              })}
            </svg>
          ) : <div className="aspect-[1000/394]" />}
          <ul className="flex flex-wrap items-center gap-x-6 gap-y-2 mt-4 pt-4 border-t border-white/10 list-none p-0 m-0 text-xs text-white/65">
            {LEVELS.map((l) => (
              <li key={l.label} className="flex items-center gap-2"><span aria-hidden="true" className="w-2.5 h-2.5 rounded-sm" style={{ background: l.color }} />{l.label}</li>
            ))}
            {rows.length > 0 && <li className="sm:ml-auto">{num(rows.length)} {rows.length === 1 ? 'country' : 'countries'} lit up so far</li>}
          </ul>
          {status && <p role="status" className="text-center text-sm text-white/60 mt-3 mb-0">{status}</p>}
        </div>
        {rows.length > 0 && (
          <>
            <ol className="grid sm:grid-cols-2 gap-x-10 mt-6 p-0 list-none">
              {(all ? rows : rows.slice(0, TOP)).map(([code, n]) => (
                <li key={code} className="flex justify-between gap-4 py-2 border-b border-white/10 text-sm text-white/75">
                  <span>{countryName(code)}</span><b className="text-white">{num(n)}</b>
                </li>
              ))}
            </ol>
            {rows.length > TOP && (
              <div className="text-center mt-4">
                <button type="button" className="fx-btn-secondary" aria-expanded={all} onClick={() => setAll(!all)}>
                  {all ? 'Show fewer' : `All ${rows.length} countries`}
                </button>
              </div>
            )}
          </>
        )}
        <p className="text-center text-xs text-white/55 mt-5 mb-0">
          Country counts include only downloads started with the buttons on this site. We keep a country total, never an IP address. <a className="text-[#aeb4ff]" href="/privacy">Privacy</a>
        </p>
      </div>
    </section>
  )
}
