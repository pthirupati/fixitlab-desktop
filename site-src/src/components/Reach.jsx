import { useState } from 'react'
import { num, useJson } from '../lib'

const regions = typeof Intl.DisplayNames === 'function' ? new Intl.DisplayNames(['en'], { type: 'region' }) : null
const countryName = (code) => { try { return regions?.of(code) || code } catch { return code } }
const TOP = 10

/** Where downloads started. Only totals recorded by /api/download are shown; nothing is estimated. */
export default function Reach({ release }) {
  const map = useJson('/map/world.json')
  const reach = useJson('/api/reach', undefined)
  const [all, setAll] = useState(false)
  const rows = Object.entries(reach?.countries || {}).sort((a, b) => b[1] - a[1] || countryName(a[0]).localeCompare(countryName(b[0])))
  const max = rows[0]?.[1] || 1
  const counted = rows.reduce((sum, [, n]) => sum + n, 0)

  let status = null
  if (reach === undefined) status = 'Loading country data…'
  else if (!reach || !reach.configured) status = 'Country data is not available yet. The installer total comes from GitHub.'
  else if (!rows.length) status = 'Country data is being collected. No download has been recorded by country yet.'

  const stats = [
    [release ? num(release.total) : '—', 'installer downloads (GitHub release statistics)'],
    ...(rows.length ? [
      [num(rows.length), rows.length === 1 ? 'country' : 'countries'],
      [num(counted), `downloads by country${reach.since ? ` since ${reach.since}` : ''}`],
    ] : []),
  ]

  return (
    <section id="reach" className="fx-home-section" style={{ paddingTop: 0 }}>
      <div className="fx-home-section-inner max-w-[1100px]">
        <div className="text-center max-w-[640px] mx-auto mb-8">
          <h2 className="fx-home-title">Global reach</h2>
          <p className="fx-home-sub mx-auto">Where FixItLab is being downloaded from.</p>
        </div>
        <dl className="flex flex-wrap justify-center gap-x-12 gap-y-4 mb-8 text-center">
          {stats.map(([value, label]) => (
            <div key={label} className="flex flex-col-reverse">
              <dt className="text-xs text-white/55 max-w-[220px]">{label}</dt>
              <dd className="m-0 text-3xl font-extrabold text-white">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="rounded-2xl p-3 sm:p-5" style={{ background: 'rgba(255,255,255,.02)', border: '1px solid rgba(255,255,255,.08)' }}>
          {map ? (
            <svg viewBox={`0 0 ${map.width} ${map.height}`} className="block w-full h-auto" role="img"
              aria-label={rows.length ? `World map with a marker on ${rows.length} countries, listed below` : 'World map with no country markers yet'}>
              <path d={map.land} fill="rgba(143,152,255,.17)" stroke="rgba(143,152,255,.35)" strokeWidth="0.5" />
              {rows.map(([code, n]) => map.points[code] && (
                <circle key={code} cx={map.points[code][0]} cy={map.points[code][1]} r={4 + 10 * Math.sqrt(n / max)}
                  fill="rgba(86,224,176,.6)" stroke="#56e0b0" strokeWidth="1.2">
                  <title>{`${countryName(code)}: ${num(n)}`}</title>
                </circle>
              ))}
            </svg>
          ) : <div className="aspect-[1000/394]" />}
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
