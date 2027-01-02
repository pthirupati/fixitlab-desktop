import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import AutoBackupSection from './AutoBackupSection'
import BackupSection from './BackupSection'
import StorageSection from './StorageSection'
import ComponentsSection from './ComponentsSection'
import EraseSection from './EraseSection'
import RemoveDownloadsDialog from '../components/interviews/RemoveDownloadsDialog'
import { desktopApi, waitForJob, errMsg } from './api'
import { ChoiceCard, Pill, ProgressBar, Spinner } from './ui'
import AccessibilityCard from '../components/settings/AccessibilityCard'
import OllamaPanel from './OllamaPanel'
import { MODELS } from './localModels'
import ConnectionBadge, { useConnectivity, connectionDetail } from './ConnectionBadge'
import { RefreshCw, WifiOff } from '../ui/eagerIcons'

function fmtSize(bytes) {
  if (!bytes) return ''
  return bytes > 1048576 ? `${(bytes / 1048576).toFixed(0)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function Section({ title, children, right }) {
  return (
    <section className="glass-card rounded-2xl p-5 mb-5">
      <div className="flex items-center justify-between gap-3 mb-3">
        <h2 className="text-lg font-semibold m-0 text-white">{title}</h2>{right}
      </div>
      {children}
    </section>
  )
}

export default function DesktopSettings() {
  const [status, setStatus] = useState(null)
  const [cfg, setCfg] = useState(null)
  const [upd, setUpd] = useState(null)
  const [checking, setChecking] = useState(false)
  const [installing, setInstalling] = useState('')
  const [job, setJob] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [dl, setDl] = useState(null) // app installer download: {state, percent, message, error, version}
  const [choice, setChoice] = useState('') // version picked in the list; '' is the latest
  const conn = useConnectivity()
  const [pickedModel, setPickedModel] = useState('') // saved once it is downloaded and ready
  const [freeing, setFreeing] = useState(false)
  const [freed, setFreed] = useState(0) // remounts the model panel, whose status is stale after a removal
  const [params, setParams] = useSearchParams()
  const alive = useRef(true)

  const load = useCallback(async () => {
    setLoadError('')
    try {
      const [s, c, u, cat] = await Promise.all([desktopApi.status(), desktopApi.getSetup(), desktopApi.updates(), desktopApi.catalog()])
      if (!alive.current) return
      setStatus(s); setCfg(c); setUpd(u); setCatalog(cat)
      // A download finished or still running from before is picked up, never started again.
      if (u?.download_job) followDownload(u.download_job, u.app?.latest)
      else if (u?.downloaded) setDl({ state: 'done', percent: 100, version: u.downloaded })
    } catch (e) { if (alive.current) setLoadError(errMsg(e)); toast.error(errMsg(e)) }
  }, [])
  useEffect(() => { alive.current = true; load(); return () => { alive.current = false } }, [load])

  const check = async () => {
    setChecking(true)
    try {
      const u = await desktopApi.checkUpdates()
      setUpd(u)
      if (u?.download_job && dl?.state !== 'running') followDownload(u.download_job, u.app?.latest) // started by automatic updates
    } catch (e) { toast.error(errMsg(e)) } finally { setChecking(false) }
  }

  // Help > Check for Updates in the application menu opens this page with ?check=1.
  const wantsCheck = params.get('check') === '1'
  useEffect(() => {
    if (!wantsCheck) return
    setParams({}, { replace: true })
    check()
  }, [wantsCheck]) // eslint-disable-line react-hooks/exhaustive-deps

  // `version` is the job's tag: empty means the latest.
  const followDownload = async (j, latest) => {
    const version = j.tag || latest || ''
    try {
      setDl({ ...j, version })
      const done = await waitForJob(j.id, (x) => alive.current && setDl({ ...x, version }))
      if (!alive.current) return
      if (done.state === 'cancelled') { setDl(null); toast('Download cancelled') } else { setDl({ ...done, version }); toast.success('Update downloaded and verified') }
    } catch (e) { if (alive.current) setDl({ state: 'error', percent: 0, error: errMsg(e), version }); toast.error(errMsg(e)) }
  }
  const downloadApp = async (version) => {
    const latest = upd?.app?.latest
    setDl({ state: 'running', percent: 0, message: 'Starting…', version })
    try {
      await followDownload(await desktopApi.downloadApp(version === latest ? '' : version), latest)
    } catch (e) { if (alive.current) setDl({ state: 'error', percent: 0, error: errMsg(e), version }); toast.error(errMsg(e)) }
  }
  const cancel = async (id) => {
    try { await desktopApi.cancelJob(id) } catch (e) { toast.error(errMsg(e)) }
  }
  const setAutoUpdate = async (on) => {
    try { await desktopApi.saveSetup({ auto_update: on }); setUpd((u) => ({ ...u, auto_update: on })) } catch (e) { toast.error(errMsg(e)) }
  }
  const openInstaller = async () => {
    try {
      const r = await desktopApi.openInstaller()
      toast(r?.restarting ? 'Installing the update. FixItLab will close and open again by itself.' : 'Installer opened. Close FixItLab, then follow the installer.', { duration: 8000 })
    } catch (e) { toast.error(errMsg(e)) }
  }

  const installPack = async (id) => {
    setInstalling(id); setJob(null)
    try {
      const j = await desktopApi.installPack(id)
      const done = await waitForJob(j.id, (s) => alive.current && setJob(s))
      if (done.state === 'cancelled') toast('Download cancelled'); else toast.success('Content updated')
      await load()
    } catch (e) { toast.error(errMsg(e)) } finally { if (alive.current) { setInstalling(''); setJob(null) } }
  }

  const removePack = async (p) => {
    if (!window.confirm(`Remove “${p.title}” and go back to the labs that came with the app? Your progress is kept.`)) return
    setInstalling(p.id); setJob(null)
    try {
      const j = await desktopApi.removePack(p.id)
      await waitForJob(j.id, (s) => alive.current && setJob(s))
      toast.success('Built-in content restored'); await load()
    } catch (e) { toast.error(errMsg(e)) } finally { if (alive.current) { setInstalling(''); setJob(null) } }
  }

  const refreshCatalog = async () => {
    setInstalling('catalog'); setJob(null)
    try {
      const j = await desktopApi.refreshCatalog()
      await waitForJob(j.id, (s) => alive.current && setJob(s), { intervalMs: 1500 })
      toast.success('Content refreshed'); await load()
    } catch (e) { toast.error(errMsg(e)) } finally { if (alive.current) { setInstalling(''); setJob(null) } }
  }

  const saveCfg = async (patch) => {
    try { setCfg(await desktopApi.saveSetup(patch)); toast.success('Saved') } catch (e) { toast.error(errMsg(e)) }
  }

  if ((!status || !cfg) && loadError) {
    return (
      <div className="p-8">
        <h1 className="text-xl font-bold text-white mt-0">Settings &amp; Updates</h1>
        <p role="alert" className="text-sm text-amber-300">Settings could not be loaded. {loadError}</p>
        <button type="button" className="btn-secondary text-sm" onClick={load}>Retry</button>
      </div>
    )
  }
  if (!status || !cfg) {
    return <div className="p-8 text-surface-400 flex items-center gap-2"><Spinner /> Loading…</div>
  }
  const app = upd?.app
  // Every release newer than this one, latest first. Older ones are never offered.
  const releases = app?.update_available ? (app.releases?.length ? app.releases
    : [{ version: app.latest, notes: app.notes, download_url: app.download_url, latest: true }]) : []
  const picked = releases.find((r) => r.version === (dl?.state === 'running' ? dl.version : choice)) || releases[0]
  const ready = dl?.state === 'done' ? dl.version || app?.latest : ''
  const target = picked?.version
  const staying = ready || target // the version this screen is about to install
  const packs = (upd?.packs || []).filter((p) => p.compatible)

  return (
    <div className="max-w-3xl mx-auto p-4 sm:p-6">
      <h1 className="text-2xl font-bold text-white mt-0 mb-1">Settings &amp; Updates</h1>
      <p className="text-sm text-surface-400 mt-0 mb-6">FixItLab Desktop {status.version}. Runs entirely on this computer.</p>

      <Section title="Updates" right={
        <div className="flex items-center gap-2 flex-wrap justify-end">
          <ConnectionBadge conn={conn} to="/desktop" />
          <button className="btn-secondary text-sm inline-flex items-center gap-2" onClick={async () => { await conn.recheck(); await check() }} disabled={checking}>
            <RefreshCw size={14} className={checking ? 'animate-spin' : ''} /> {checking ? 'Checking…' : 'Check for updates'}
          </button>
        </div>}>
        <p className={`text-sm mt-0 mb-3 ${conn.online ? 'text-emerald-300' : conn.online === false ? 'text-red-300' : 'text-surface-400'}`} role="status">
          {connectionDetail(conn)}
        </p>
        {(upd?.offline || conn.online === false) && (
          <p className="text-sm text-amber-300 flex items-center gap-2 mt-0"><WifiOff size={14} /> Updates cannot be checked or downloaded right now. Your labs, scenarios and progress still work. Use “Check for updates” to retry.</p>
        )}
        {upd?.error && <p role="alert" className="text-sm text-amber-300 mt-0">{upd.error}</p>}
        {upd?.failed_version && <p role="alert" className="text-sm text-amber-300 mt-0">Version {upd.failed_version} did not start, so the previous version was restored. Your progress is unchanged.</p>}
        {app && (
          <div className="rounded-xl border border-white/10 p-3 mb-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="m-0 text-sm font-semibold text-white">App version {app.current}</p>
                <p className="m-0 text-xs text-surface-400">
                  {app.update_available ? `Version ${app.latest} is available${app.required ? ' (required)' : ''}` : app.latest ? 'You are up to date.' : conn.online === false ? 'Latest version unknown while offline' : upd.error ? 'Latest version could not be checked' : 'You have the latest version'}
                </p>
              </div>
              <div className="flex items-center gap-2 flex-wrap justify-end">
                {picked?.download_url && ready !== target && (
                  <button className={ready ? 'btn-secondary text-sm' : 'btn-primary text-sm'} disabled={dl?.state === 'running' || !conn.online} onClick={() => downloadApp(target)}>
                    {dl?.state === 'running' ? 'Downloading…' : `Download ${target}`}
                  </button>)}
                {ready && <button className="btn-primary text-sm" onClick={openInstaller}>Install {ready}</button>}
              </div>
            </div>
            {releases.length > 1 && (
              <label className="flex items-center gap-2 text-xs text-surface-300 mt-3">
                Version to install
                <select className="rounded-lg border border-white/10 bg-[#0d1224] px-2 py-1 text-xs text-white" value={target} disabled={dl?.state === 'running'} onChange={(e) => setChoice(e.target.value)}>
                  {releases.map((r) => <option key={r.version} value={r.version}>{r.version}{r.latest ? ' (latest)' : ''}</option>)}
                </select>
              </label>)}
            {picked?.notes && <p className="text-xs text-surface-300 mt-2 mb-0 whitespace-pre-line">{picked.notes}</p>}
            {dl?.state === 'running' && <div className="mt-3"><ProgressBar percent={dl.percent ?? 0} label={dl.message} />
              {dl.id && <button className="btn-secondary text-sm mt-2" onClick={() => cancel(dl.id)}>Cancel download</button>}</div>}
            {dl?.state === 'error' && <p role="alert" className="text-xs text-red-300 mt-2 mb-0">{dl.error} <button className="underline" onClick={() => downloadApp(dl.version || target)}>Retry</button></p>}
            {ready && <p className="text-xs text-emerald-300 mt-2 mb-0">Version {ready} is downloaded and verified. {upd.in_place ? 'Choose Install: FixItLab updates itself and restarts.' : 'Choose Install to open the installer, close FixItLab and follow its steps.'} Your progress is kept.</p>}
            {app.update_available && upd.auto_update && staying !== app.latest && <p className="text-xs text-amber-300 mt-2 mb-0">Automatic updates are on, so after installing {staying} FixItLab moves on to the latest version, {app.latest}. Turn them off to stay on {staying}.</p>}
            {app.update_available && !ready && <p className="text-xs text-surface-500 mt-2 mb-0">{conn.online ? 'Your progress is kept. The download is checked against the signed update list before it is installed. Older versions than yours are not offered.' : 'You are offline. Reconnect to download this update.'}</p>}
          </div>
        )}
        {upd && (
          <label className="flex items-start gap-2 text-sm text-surface-300 mb-1">
            <input type="checkbox" checked={!!upd.auto_update} onChange={(e) => setAutoUpdate(e.target.checked)} />
            <span>Update automatically: new versions download in the background and {upd.in_place ? 'install the next time FixItLab starts' : 'wait here for you to open the installer'}. New content packs are added as they are found.</span>
          </label>
        )}
        {packs.length > 0 && <h3 className="text-sm font-semibold text-white mt-4 mb-2">Scenario &amp; content packs</h3>}
        {packs.map((p) => (
          <div key={p.id} className="rounded-xl border border-white/10 p-3 mb-2">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="m-0 text-sm font-semibold text-white">{p.title}</p>
                <p className="m-0 text-xs text-surface-400">
                  {p.installed ? `Installed ${p.installed}` : 'Not installed'}{p.update_available ? ` · ${p.latest} available${p.size ? ` (${fmtSize(p.size)} download)` : ''}` : ' · up to date'}
                </p>
              </div>
              {p.installed && <button className="btn-secondary text-sm ml-auto" disabled={!!installing} onClick={() => removePack(p)}>Remove</button>}
              {p.update_available
                ? <button className="btn-primary text-sm" disabled={!!installing} onClick={() => installPack(p.id)}>{installing === p.id ? 'Installing…' : p.installed ? 'Update' : 'Install'}</button>
                : <Pill ok>Up to date</Pill>}
            </div>
            {installing === p.id && <div className="mt-3"><ProgressBar percent={job?.percent ?? 0} label={job?.message} />
              {job?.id && job.percent < 72 && <button className="btn-secondary text-sm mt-2" onClick={() => cancel(job.id)}>Cancel download</button>}</div>}
            {p.notes && <p className="text-xs text-surface-400 mt-2 mb-0">{p.notes}</p>}
          </div>
        ))}
        {upd && !upd.offline && !upd.error && !app?.update_available && packs.every((p) => !p.update_available) && (
          <p className="text-sm text-surface-400 m-0">Everything is up to date.</p>)}
        {catalog?.needs_refresh && (
          <div className="rounded-xl border border-accent-cyan/30 bg-accent-cyan/5 p-3 mt-3">
            <p className="text-sm text-white m-0">New built-in content is ready to apply.</p>
            <button className="btn-primary text-sm mt-2" disabled={!!installing} onClick={refreshCatalog}>{installing === 'catalog' ? 'Applying…' : 'Apply now'}</button>
            {installing === 'catalog' && <div className="mt-3"><ProgressBar percent={job?.percent ?? 0} label={job?.message} /></div>}
          </div>
        )}
      </Section>

      <Section title="Change control in labs">
        <div role="radiogroup" aria-label="Change control" className="space-y-2">
          <ChoiceCard selected={cfg.change_mode !== 'relaxed'} onClick={() => saveCfg({ change_mode: 'enforced' })} title="Enforced">
            As at work: a reboot, a patch or a configuration edit on a company system waits for an approved change.
          </ChoiceCard>
          <ChoiceCard selected={cfg.change_mode === 'relaxed'} onClick={() => saveCfg({ change_mode: 'relaxed' })} title="Relaxed">
            Those actions run at once and are noted on the incident as done without a change. Nothing is approved for you.
          </ChoiceCard>
        </div>
        {cfg.change_mode === 'relaxed' && (
          <p role="status" className="text-sm text-amber-300 mt-3 mb-0">Change control is relaxed in labs.</p>
        )}
        <p className="text-xs text-surface-500 mt-2 mb-0">Drills and company changes on the Service operations page still need a change.</p>
      </Section>

      <Section title="Interview AI">
        <div role="radiogroup" aria-label="Interview engine" className="space-y-2 mb-4">
          <ChoiceCard selected={cfg.interview_llm !== 'ollama'} onClick={() => saveCfg({ interview_llm: 'builtin' })} title="Built-in engine">Offline, no download.</ChoiceCard>
          <ChoiceCard selected={cfg.interview_llm === 'ollama'} onClick={() => cfg.ollama_model ? saveCfg({ interview_llm: 'ollama' }) : toast('Set up a model below first')} title={`Local AI${cfg.ollama_model ? ` (${cfg.ollama_model})` : ''}`}>
            More natural wording from a free model running on this computer.
          </ChoiceCard>
        </div>
        <fieldset className="space-y-1 mb-3 text-xs text-surface-400">
          <legend className="text-surface-300">Local AI model</legend>
          {MODELS.map((m) => (
            <label key={m.id} className="flex items-start gap-1.5">
              <input type="radio" name="local-ai-model" checked={(pickedModel || cfg.ollama_model) === m.id} onChange={() => setPickedModel(m.id)} />
              <span>{m.label}</span>
            </label>
          ))}
        </fieldset>
        <OllamaPanel key={`${freed}${pickedModel}`} recommendedModel={pickedModel || cfg.ollama_model} onReady={(m) => { if (m !== cfg.ollama_model) saveCfg({ ollama_model: m, interview_llm: 'ollama' }) }} />
        <button type="button" className="btn-secondary text-sm mt-4" onClick={() => setFreeing(true)}>
          Remove downloaded interview models
        </button>
        {freeing && <RemoveDownloadsDialog manual onClose={async () => { setFreeing(false); await load(); setFreed((n) => n + 1) }} />}
      </Section>

      <ComponentsSection key={`c${freed}`} onChanged={() => setFreed((n) => n + 1)} />

      <StorageSection key={freed} onRemoved={async () => { await load(); setFreed((n) => n + 1) }} />

      <AccessibilityCard />
      <BackupSection />
      <AutoBackupSection />
      <EraseSection />

      <Section title="About &amp; privacy">
        <dl className="text-sm text-surface-300 grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5 m-0">
          <dt className="text-surface-500">Version</dt><dd className="m-0">{status.version}</dd>
          <dt className="text-surface-500">Data folder</dt><dd className="m-0 break-all">{status.data_dir}</dd>
        </dl>
        <p className="text-xs text-surface-500 mt-3 mb-0">
          Your progress, notes and interview transcripts stay on this computer. <Link to="/privacy" className="text-accent-cyan">What uses the network</Link>.
        </p>
        <label className="flex items-start gap-2 text-sm text-surface-300 mt-3">
          <input type="checkbox" checked={cfg.version_report === 'yes'} onChange={(e) => saveCfg({ version_report: e.target.checked ? 'yes' : 'no' })} />
          <span>Share the app version and operating system, once a month and after an update (then also the previous version), to show which versions are in use. Nothing else is sent.</span>
        </label>
        <p className="text-xs text-surface-500 mt-2 mb-0">
          FixItLab Desktop is provided as is, for personal learning. Code you write in coding labs runs on this computer. <Link to="/terms" className="text-accent-cyan">Terms of use</Link>.
        </p>
        <button className="btn-secondary text-sm mt-4" onClick={async () => { await desktopApi.saveSetup({ setup_complete: false }); window.location.assign('/') }}>Run setup again</button>
      </Section>
    </div>
  )
}
