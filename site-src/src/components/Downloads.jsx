import { useEffect, useState } from 'react'
import { Apple, Monitor, Terminal, Download } from 'lucide-react'
import { Link, num } from '../lib'

const CARDS = [
  { id: 'mac', icon: Apple, name: 'macOS', sub: 'Apple Silicon (M-series) and Intel', ext: '.dmg', needs: 'macOS 13 or newer' },
  { id: 'win', icon: Monitor, name: 'Windows', sub: '64-bit, Windows 10 and 11', ext: '.exe', needs: 'Windows 10 (64-bit) or newer' },
  { id: 'linux', icon: Terminal, name: 'Linux', sub: '64-bit (x86_64), AppImage', ext: '.AppImage', needs: 'Any modern 64-bit distribution' },
]
const family = (p) => (p ? p.split('-')[0] : '')

/** Label, link and caption for the "Download for <your OS>" buttons. */
export function primaryDownload({ platform, archKnown, release }) {
  const api = window.FXL
  const known = platform && platform !== 'other'
  const askChip = known && platform.startsWith('mac') && !archKnown
  const asset = known && !askChip ? release?.by[platform] : null
  return {
    href: asset ? asset.browser_download_url : '#get',
    label: known ? `Download for ${api.short[platform]}` : 'Download free',
    note: !known
      ? 'Runs on macOS, Windows and Linux.'
      : askChip
        ? 'Choose Apple Silicon or Intel below · free'
        : [release?.version && `v${release.version}`, api.labels[platform], asset && api.mb(asset.size), 'free'].filter(Boolean).join(' · '),
  }
}

export default function DownloadCards({ platform, release }) {
  const [chip, setChip] = useState('mac-arm64')
  useEffect(() => { if (platform === 'mac-x64') setChip('mac-x64') }, [platform])
  const { repo, mb } = window.FXL
  const keys = { mac: chip, win: 'win-x64', linux: 'linux-x64' }

  return (
    <>
      <div className="grid gap-4 md:grid-cols-3">
        {CARDS.map(({ id, icon: Icon, name, sub, ext, needs }) => {
          const asset = release?.by[keys[id]]
          const mine = family(platform) === (id === 'win' ? 'win' : id)
          return (
            <article key={id} className="flex flex-col rounded-2xl p-6" style={{ background: 'rgba(255,255,255,.03)', border: `1px solid ${mine ? 'rgba(109,120,255,.7)' : 'rgba(255,255,255,.08)'}` }}>
              <div className="flex items-center gap-3 mb-4">
                <span className="w-11 h-11 rounded-xl flex items-center justify-center shrink-0 text-[#aeb4ff]" style={{ background: 'rgba(109,120,255,.14)', border: '1px solid rgba(109,120,255,.3)' }}>
                  <Icon size={22} />
                </span>
                <div>
                  <h3 className="text-lg font-bold text-white">{name}{mine && <span className="ml-2 text-[10px] uppercase tracking-wider text-[#aeb4ff]">your system</span>}</h3>
                  <p className="text-xs text-white/55">{sub}</p>
                </div>
              </div>
              {id === 'mac' && (
                <div className="inline-flex self-start rounded-lg border border-white/10 overflow-hidden mb-3" role="group" aria-label="Mac chip">
                  {[['mac-arm64', 'Apple Silicon'], ['mac-x64', 'Intel']].map(([key, label]) => (
                    <button key={key} type="button" aria-pressed={chip === key} onClick={() => setChip(key)} className={`px-3 py-1.5 text-xs font-semibold ${chip === key ? 'bg-[rgba(109,120,255,.25)] text-white' : 'text-white/55'}`}>
                      {label}
                    </button>
                  ))}
                </div>
              )}
              <ul className="text-sm text-white/60 space-y-1.5 mb-5 flex-1 list-none p-0">
                <li>{release?.version ? `Version v${release.version}` : 'Latest version on GitHub'}</li>
                <li>Installer {ext}{asset ? ` · ${mb(asset.size)}` : ''}</li>
                <li>{needs}</li>
                <li>4 GB RAM minimum, 8 GB recommended</li>
              </ul>
              <a href={asset ? asset.browser_download_url : `${repo}/releases/latest`} className="fx-btn-primary justify-center">
                <Download size={16} /> Download {ext}
              </a>
              <p className="text-xs text-white/55 mt-3 mb-0 min-h-[1.2em]">
                {asset ? `${num(asset.download_count || 0)} downloads of this version` : ''}
              </p>
            </article>
          )
        })}
      </div>
      <p className="text-center text-sm text-white/55 mt-6">
        <b className="text-white">{release ? num(release.total) : '—'}</b> installer downloads so far (GitHub release statistics) ·{' '}
        <Link to="/download#install" className="text-[#aeb4ff]">First launch help</Link> ·{' '}
        <Link to="/releases" className="text-[#aeb4ff]">All versions and checksums</Link>
      </p>
      <p className="text-center text-xs text-white/55 mt-2">The installers are not code-signed, so your system asks you to confirm the first launch.</p>
    </>
  )
}
