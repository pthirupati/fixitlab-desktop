import { useEffect, useState, useCallback, useRef } from 'react'
import { desktopApi, errMsg, openExternal } from './api'
import { ChoiceCard, Pill, Spinner, Stat } from './ui'
import { gigabytes } from './OllamaPanel'
import RestoreOnFirstRun from './RestoreOnFirstRun'
import { FixitLogo } from '../components/design'

const STEPS = ['Welcome', 'Your computer', 'Labs', 'AI interviews', 'Ready']

export default function SetupWizard({ onDone }) {
  const [step, setStep] = useState(0)
  const [probe, setProbe] = useState(null)
  const [probeError, setProbeError] = useState('')
  const [labRuntime, setLabRuntime] = useState('simulation')
  const [llm, setLlm] = useState('builtin') // builtin | ollama
  const [model, setModel] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  const runProbe = useCallback(async () => {
    setProbe(null); setProbeError('')
    try {
      const p = await desktopApi.probe()
      setProbe(p)
      setLabRuntime(p.recommended.lab_runtime)
      setModel(p.recommended.ollama_model)
      setLlm(p.ai_plan?.possible ? 'ollama' : 'builtin')
      if (p.ai_plan?.possible) setModel(p.ai_plan.model)
    } catch (e) {
      setProbeError(errMsg(e, 'Could not check this computer. Safe defaults will be used.'))
      setProbe({ recommended: { lab_runtime: 'simulation', ollama_model: '' }, docker: {}, ollama: {} })
      setLabRuntime('simulation'); setLlm('builtin')
    }
  }, [])
  useEffect(() => { runProbe() }, [runProbe])

  // With local AI chosen, finishing starts its download in the background (the server keeps at it).
  const finish = async () => {
    setSaving(true); setSaveError('')
    try {
      const local = llm === 'ollama' && !!model
      await desktopApi.saveSetup({
        lab_runtime: labRuntime,
        interview_llm: local ? 'ollama' : 'builtin',
        ollama_model: local ? model : '',
        ai_setup: local ? 'pending' : '',
        setup_complete: true,
      })
      onDone()
    } catch (e) {
      setSaveError(errMsg(e)); setSaving(false)
    }
  }

  // Each step replaces the content, so move focus to its heading for keyboard and screen reader users.
  const panel = useRef(null)
  const shownStep = useRef(0)
  useEffect(() => {
    if (shownStep.current === step) return
    shownStep.current = step
    const heading = panel.current?.querySelector('h1, h2')
    if (heading) { heading.tabIndex = -1; heading.focus() }
  }, [step])

  const next = () => setStep((s) => Math.min(STEPS.length - 1, s + 1))
  const back = () => setStep((s) => Math.max(0, s - 1))
  const rec = probe?.recommended
  const dockerUp = !!probe?.docker?.running
  const plan = probe?.ai_plan
  const gemmaNote = model.startsWith('gemma') && (
    <p className="text-xs text-surface-400 mt-1 mb-0">
      {model} is provided under Google&apos;s Gemma Terms of Use; downloading it means you accept them.{' '}
      <button type="button" className="text-indigo-300 underline" onClick={() => openExternal('https://ai.google.dev/gemma/terms')}>Read the terms</button>
    </p>
  )

  return (
    <div className="min-h-screen bg-surface-950 text-white flex items-center justify-center p-4">
      <main className="w-full max-w-2xl" aria-label="First-time setup">
        <div className="flex justify-center mb-6"><FixitLogo size="lg" to={null} /></div>
        <ol className="flex items-center justify-center gap-2 mb-5" aria-label="Setup progress">
          {STEPS.map((s, i) => (
            <li key={s} aria-current={i === step ? 'step' : undefined}
              className={`h-1.5 w-12 rounded-full ${i <= step ? 'bg-accent-cyan' : 'bg-white/15'}`} title={s} />
          ))}
        </ol>

        <div ref={panel} className="glass-card rounded-2xl p-6 sm:p-8">
          {step === 0 && (
            <section>
              <h1 className="text-2xl font-bold m-0">Welcome to FixItLab</h1>
              <p className="text-surface-300 mt-3 mb-0">
                Everything runs on this computer: labs, scenarios, mock interviews and your progress.
                No account, no subscription, no server. Settings are picked for your computer automatically; you can start right away or customise them.
              </p>
              <ul className="text-sm text-surface-400 mt-4 space-y-1 list-disc pl-5">
                <li>Your data stays on this machine.</li>
                <li>The app goes online to check for new scenarios and updates. It reports its version only if you say yes.</li>
              </ul>
              {plan?.possible && (
                <div className="mt-4 rounded-lg border border-surface-700 px-3 py-2">
                  <label className="flex items-start gap-2 text-sm text-surface-300">
                    <input type="checkbox" className="mt-0.5" checked={llm === 'ollama'}
                      onChange={(e) => setLlm(e.target.checked ? 'ollama' : 'builtin')} />
                    <span>
                      Set up local AI for mock interviews ({model}).{' '}
                      {plan.total_bytes ? `Downloads about ${gigabytes(plan.total_bytes)} in the background.` : 'Already on this computer.'}{' '}
                      Free, with no account or key. Untick to skip.
                    </span>
                  </label>
                  {llm === 'ollama' && gemmaNote}
                </div>
              )}
              {plan?.reason && <p className="text-xs text-amber-300 mt-3 mb-0">{plan.reason}</p>}
              <RestoreOnFirstRun />
            </section>
          )}

          {step === 1 && (
            <section>
              <h2 className="text-xl font-bold m-0">Checking your computer</h2>
              {!probe && <p className="text-sm text-surface-400 mt-4 flex items-center gap-2"><Spinner /> Looking at memory, disk and tools…</p>}
              {probe && (
                <>
                  {probeError && <p role="alert" className="text-sm text-amber-300 mt-3">{probeError}</p>}
                  {probe.ram_gb !== undefined && (
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4">
                      <Stat label="System" value={`${probe.os} ${probe.arch}`} />
                      <Stat label="Memory" value={probe.ram_gb ? `${probe.ram_gb} GB` : 'Unknown'} />
                      <Stat label="CPU cores" value={probe.cpu_count ?? 'Unknown'} />
                      <Stat label="Free disk" value={probe.disk_free_gb ? `${probe.disk_free_gb} GB` : 'Unknown'} />
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 mt-4">
                    <Pill ok={dockerUp}>{dockerUp ? 'Docker running' : probe.docker?.installed ? 'Docker not running' : 'Docker not installed'}</Pill>
                    {probe.ollama?.installed && <Pill ok>{probe.ollama.running ? 'Ollama running' : 'Ollama installed'}</Pill>}
                  </div>
                  <p className="text-sm text-surface-300 mt-4 mb-0">{rec?.lab_runtime_reason}</p>
                  <p className="text-sm text-surface-300 mt-1 mb-0">{rec?.ollama_reason}</p>
                  <button className="btn-secondary text-xs mt-4" onClick={runProbe}>Check again</button>
                </>
              )}
            </section>
          )}

          {step === 2 && (
            <section>
              <h2 className="text-xl font-bold m-0">How should labs run?</h2>
              <div role="radiogroup" aria-label="Lab runtime" className="space-y-2 mt-4">
                <ChoiceCard selected={labRuntime === 'simulation'} onClick={() => setLabRuntime('simulation')}
                  title="Built-in lab simulator" badge={rec?.lab_runtime === 'simulation' ? 'Recommended' : ''}>
                  Light and instant. Needs nothing else installed and runs on any laptop.
                </ChoiceCard>
                <ChoiceCard selected={labRuntime === 'docker'} disabled={!dockerUp} onClick={() => setLabRuntime('docker')}
                  title="Docker containers" badge={rec?.lab_runtime === 'docker' ? 'Recommended' : ''}>
                  {dockerUp
                    ? 'Real containers for the labs that support them. Uses more memory.'
                    : 'Docker is not running. Install and start Docker Desktop to enable this, then check again.'}
                </ChoiceCard>
              </div>
              {!dockerUp && (
                <div className="flex gap-2 mt-3">
                  <button className="btn-secondary text-xs" onClick={() => openExternal('https://www.docker.com/products/docker-desktop/')}>Get Docker Desktop</button>
                  <button className="btn-secondary text-xs" onClick={runProbe}>Check again</button>
                </div>
              )}
              <p className="text-xs text-surface-500 mt-3 mb-0">If Docker stops later, labs switch to the simulator automatically.</p>
            </section>
          )}

          {step === 3 && (
            <section>
              <h2 className="text-xl font-bold m-0">Mock interviews</h2>
              <div role="radiogroup" aria-label="Interview engine" className="space-y-2 mt-4">
                <ChoiceCard selected={llm === 'builtin'} onClick={() => setLlm('builtin')}
                  title="Built-in engine" badge={!plan?.possible ? 'Recommended' : ''}>
                  Works offline with no download. Rule-based follow-up questions and scoring.
                </ChoiceCard>
                <ChoiceCard selected={llm === 'ollama'} disabled={!plan?.possible} onClick={() => setLlm('ollama')}
                  title={`Local AI (${plan?.possible ? model : 'not available on this computer'})`} badge={plan?.possible ? 'Recommended' : ''}>
                  More natural interviewer wording using a free model that runs on this computer. {plan?.total_bytes ? `About ${gigabytes(plan.total_bytes)}, downloaded once in the background. ` : ''}Nothing is sent online.
                </ChoiceCard>
              </div>
              {llm === 'ollama' && gemmaNote}
              {plan?.reason && <p className="text-xs text-amber-300 mt-2 mb-0">{plan.reason}</p>}
              <p className="text-xs text-surface-500 mt-3 mb-0">You can change this any time in Settings. If the model is slow or unavailable, interviews fall back to the built-in engine.</p>
            </section>
          )}

          {step === 4 && (
            <section>
              <h2 className="text-xl font-bold m-0">You are all set</h2>
              <ul className="text-sm text-surface-300 mt-4 space-y-1.5 list-disc pl-5">
                <li>Labs: {labRuntime === 'docker' ? 'Docker containers' : 'built-in simulator'}</li>
                <li>Interviews: {llm === 'ollama' && model ? `local AI (${model}), set up in the background; the built-in engine until it is ready` : 'built-in engine'}</li>
                <li>All labs, scenarios, tutorials and interviews are unlocked.</li>
              </ul>
              {saveError && <p role="alert" className="text-sm text-amber-300 mt-3">{saveError}</p>}
            </section>
          )}

          <div className="flex justify-between mt-8">
            <button className="btn-secondary text-sm" onClick={back} disabled={step === 0 || saving}>Back</button>
            {step < STEPS.length - 1
              ? <div className="flex items-center gap-2">
                  {step === 0 && <button className="btn-primary text-sm" onClick={finish} disabled={!probe || saving}>{probe ? (saving ? 'Setting up…' : 'Use recommended settings') : 'Checking your computer…'}</button>}
                  <button className={step === 0 ? 'btn-secondary text-sm' : 'btn-primary text-sm'} onClick={next} disabled={step === 1 && !probe}>{step === 0 ? 'Customise' : 'Continue'}</button>
                </div>
              : <button className="btn-primary text-sm" onClick={finish} disabled={saving}>{saving ? 'Saving…' : 'Start learning'}</button>}
          </div>
        </div>
      </main>
    </div>
  )
}
