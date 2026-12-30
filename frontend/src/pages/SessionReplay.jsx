import { useState, useEffect, useRef, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { labApi } from '../api/labs'
import { Play, Pause, RotateCcw, Clock, Terminal, FastForward, Sparkles, CheckCircle2, AlertCircle } from 'lucide-react'
import toast from 'react-hot-toast'
import { PageHeader, FixitPanel } from '../components/design'
import { Terminal as XTerm } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import { loadTerminalPrefs, xtermPrefs } from '../components/terminal/terminalPrefs'

export default function SessionReplay({ embedded = false, sessionId: sessionIdProp = '' }) {
  const params = useParams()
  const sessionId = embedded ? sessionIdProp : params.sessionId
  const [replay, setReplay] = useState(null)
  const [commands, setCommands] = useState(null)
  const [loading, setLoading] = useState(true)
  // Tracked per call, not as one page-level flag: a session can legitimately
  // have a terminal recording but no command log (or vice versa), so a single
  // "load failed" bit would mislabel one of the two tabs.
  const [replayFailed, setReplayFailed] = useState(false)
  const [commandsFailed, setCommandsFailed] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [speed, setSpeed] = useState(1)
  const [tab, setTab] = useState('replay') // replay | commands | review
  const [aiReview, setAiReview] = useState(null)
  const [reviewLoading, setReviewLoading] = useState(false)

  const terminalRef = useRef(null)
  // The recording is replayed through a terminal emulator, so cursor moves and colours look as they did.
  const screenRef = useRef(null) // { term, next: index of the first event not yet written }
  const timeRef = useRef(0)
  timeRef.current = currentTime
  const timerRef = useRef(null)

  useEffect(() => {
    // allSettled, not Promise.all with per-call .catch(() => null): the old form
    // collapsed "the fetch failed" and "nothing was recorded" into the same null,
    // so a backend blip rendered the same "No terminal recording available" copy
    // as a real empty session and a user could conclude their lab work was lost.
    // (The outer .catch was also dead code — the inner catches made the Promise
    // .all unrejectable, so the failure toast never fired.)
    let active = true
    setReplayFailed(false)
    setCommandsFailed(false)
    Promise.allSettled([
      labApi.getSessionReplay(sessionId),
      labApi.getCommandHistory(sessionId),
    ]).then(([rep, cmds]) => {
      if (!active) return
      setReplay(rep.status === 'fulfilled' ? rep.value : null)
      setCommands(cmds.status === 'fulfilled' ? cmds.value : null)
      setReplayFailed(rep.status === 'rejected')
      setCommandsFailed(cmds.status === 'rejected')
      if (rep.status === 'rejected' || cmds.status === 'rejected') {
        toast.error('Failed to load session data')
      }
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [sessionId])

  const handleLoadReview = async () => {
    if (aiReview) return
    setReviewLoading(true)
    try {
      const res = await labApi.getAiReview(sessionId)
      if (res.review) {
        setAiReview(res.review)
      } else {
        const generated = await labApi.generateAiReview(sessionId)
        setAiReview(generated.review)
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Review unavailable for this session')
    } finally {
      setReviewLoading(false)
    }
  }

  const renderUpToTime = useCallback((targetTime) => {
    const host = terminalRef.current
    if (!replay?.events || !host) return
    let screen = screenRef.current
    if (!screen) {
      const term = new XTerm({
        ...xtermPrefs(loadTerminalPrefs()),
        cursorBlink: false,
        disableStdin: true,
        convertEol: true,
        rows: 22,
        fontFamily: '"JetBrains Mono", "Fira Code", monospace',
        theme: { background: '#020617', foreground: '#e2e8f0' },
      })
      term.open(host)
      screen = screenRef.current = { term, next: 0 }
    }
    const { events } = replay
    let end = 0
    while (end < events.length && events[end][0] <= targetTime) end += 1
    if (end < screen.next) { // seeking back: start the screen again
      screen.term.reset()
      screen.next = 0
    }
    let text = ''
    for (let i = screen.next; i < end; i += 1) if (events[i][1] === 'o') text += events[i][2]
    screen.next = end
    if (text) screen.term.write(text)
  }, [replay])

  const dropScreen = useCallback(() => {
    screenRef.current?.term.dispose()
    screenRef.current = null
  }, [])

  // Switching tabs removes the screen; draw it again up to where playback stands.
  useEffect(() => {
    if (tab === 'replay' && timeRef.current > 0) renderUpToTime(timeRef.current)
    return dropScreen
  }, [tab, renderUpToTime, dropScreen])

  const handlePlay = () => {
    if (!replay?.events?.length) return
    setPlaying(true)
    const startTime = currentTime
    const startReal = Date.now()

    timerRef.current = setInterval(() => {
      const elapsed = (Date.now() - startReal) / 1000 * speed
      const newTime = startTime + elapsed
      if (newTime >= replay.total_duration) {
        setCurrentTime(replay.total_duration)
        setPlaying(false)
        clearInterval(timerRef.current)
        renderUpToTime(replay.total_duration)
      } else {
        setCurrentTime(newTime)
        renderUpToTime(newTime)
      }
    }, 50)
  }

  const handlePause = () => {
    setPlaying(false)
    if (timerRef.current) clearInterval(timerRef.current)
  }

  const handleReset = () => {
    handlePause()
    setCurrentTime(0)
    dropScreen()
  }

  const handleSeek = (e) => {
    const time = parseFloat(e.target.value)
    setCurrentTime(time)
    renderUpToTime(time)
  }

  useEffect(() => {
    return () => { if (timerRef.current) clearInterval(timerRef.current) }
  }, [])

  const formatTime = (s) => {
    const m = Math.floor(s / 60)
    const sec = Math.floor(s % 60)
    return `${m.toString().padStart(2, '0')}:${sec.toString().padStart(2, '0')}`
  }

  if (loading) return (
    <div className="flex items-center justify-center min-h-[60vh]">
      <div className="w-8 h-8 border-2 border-accent-cyan/30 border-t-accent-cyan rounded-full animate-spin" />
    </div>
  )

  return (
    <div className="max-w-5xl mx-auto animate-fx-rise">
      <PageHeader
        eyebrow="Lab history"
        title="Session Replay"
        subtitle={replay?.scenario_title || commands?.scenario_title || 'Lab Session'}
        actions={
          <Link to="/lab-history" className="btn-secondary text-sm px-4 py-2">
            Back to History
          </Link>
        }
      />

      {/* Tabs */}
      <FixitPanel padding="p-1" className="inline-flex gap-1 mb-6">
        {[
          { key: 'replay', label: 'Terminal Replay', icon: Play },
          { key: 'commands', label: 'Command Log', icon: Terminal },
          { key: 'review', label: 'AI Review', icon: Sparkles },
        ].map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => { setTab(key); if (key === 'review') handleLoadReview() }}
            className={`flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              tab === key ? 'bg-white/[0.08] text-white' : 'text-surface-500 hover:text-surface-300'
            }`}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
      </FixitPanel>

      {/* Replay tab */}
      {tab === 'replay' && (
        <FixitPanel padding="p-0" className="overflow-hidden">
          {replay ? (
            <>
              {/* Terminal output */}
              <div
                ref={terminalRef}
                data-testid="replay-screen"
                className="bg-surface-950 p-4 h-[400px] overflow-auto"
              />

              {/* Playback controls */}
              <div className="p-4 border-t border-white/[0.06] space-y-3">
                {/* Seek bar */}
                <input aria-label="Replay position"
                  type="range"
                  min={0}
                  max={replay.total_duration || 1}
                  step={0.1}
                  value={currentTime}
                  onChange={handleSeek}
                  className="w-full h-1.5 bg-surface-800 rounded-full appearance-none cursor-pointer accent-accent-cyan"
                />
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    {playing ? (
                      <button type="button" onClick={handlePause} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg bg-surface-800 text-white hover:bg-surface-700" title="Pause" aria-label="Pause">
                        <Pause size={16} />
                      </button>
                    ) : (
                      <button type="button" onClick={handlePlay} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg bg-accent-cyan text-surface-950 hover:bg-accent-cyan/80" title="Play" aria-label="Play">
                        <Play size={16} />
                      </button>
                    )}
                    <button type="button" onClick={handleReset} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center rounded-lg bg-surface-800 text-surface-400 hover:text-white" title="Reset" aria-label="Reset">
                      <RotateCcw size={16} />
                    </button>

                    {/* Speed control */}
                    <div className="flex items-center gap-1 ml-2">
                      <FastForward size={14} className="text-surface-500" />
                      {[0.5, 1, 2, 4].map(s => (
                        <button
                          key={s}
                          onClick={() => setSpeed(s)}
                          className={`px-2 py-0.5 rounded text-xs font-mono ${
                            speed === s ? 'bg-accent-cyan/20 text-accent-cyan' : 'text-surface-500 hover:text-white'
                          }`}
                        >{s}x</button>
                      ))}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-surface-500">
                    <Clock size={12} />
                    {formatTime(currentTime)} / {formatTime(replay.total_duration)}
                  </div>
                </div>
              </div>
            </>
          ) : replayFailed ? (
            <div className="p-12 text-center" data-testid="replay-load-error">
              <AlertCircle size={32} className="mx-auto text-accent-red/70 mb-3" />
              <p className="text-surface-300">Couldn't load the terminal recording</p>
              <p className="text-surface-500 text-sm mt-1">
                This is a loading problem, not a missing recording — your session data is safe.
              </p>
              <button onClick={() => window.location.reload()} className="btn-secondary text-sm px-4 py-2 mt-4">
                Retry
              </button>
            </div>
          ) : (
            <div className="p-12 text-center">
              <Terminal size={32} className="mx-auto text-surface-700 mb-3" />
              <p className="text-surface-500">No terminal recording available for this session</p>
            </div>
          )}
        </FixitPanel>
      )}

      {/* Commands tab */}
      {tab === 'commands' && (
        <FixitPanel padding="p-0">
          {commands?.commands?.length > 0 ? (
            <div className="divide-y divide-surface-800">
              <div className="px-4 py-3 bg-surface-900/50 text-xs text-surface-500 flex items-center justify-between">
                <span>{commands.total_commands} commands recorded</span>
              </div>
              {commands.commands.map((cmd, i) => (
                <div key={i} className="px-4 py-3 hover:bg-surface-800/30 transition-colors">
                  <div className="flex items-center justify-between gap-4">
                    <code className="text-sm text-accent-green font-mono flex-1 break-all">
                      $ {cmd.command}
                    </code>
                    <span className="text-[10px] text-surface-600 shrink-0">
                      {new Date(cmd.timestamp).toLocaleTimeString()}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          ) : commandsFailed ? (
            <div className="p-12 text-center" data-testid="commands-load-error">
              <AlertCircle size={32} className="mx-auto text-accent-red/70 mb-3" />
              <p className="text-surface-300">Couldn't load the command log</p>
              <p className="text-surface-500 text-sm mt-1">
                This is a loading problem, not a missing log — your session data is safe.
              </p>
              <button onClick={() => window.location.reload()} className="btn-secondary text-sm px-4 py-2 mt-4">
                Retry
              </button>
            </div>
          ) : (
            <div className="p-12 text-center">
              <Terminal size={32} className="mx-auto text-surface-700 mb-3" />
              <p className="text-surface-500">No command history recorded for this session</p>
            </div>
          )}
        </FixitPanel>
      )}

      {/* AI Review tab */}
      {tab === 'review' && (
        <FixitPanel>
          {reviewLoading ? (
            <div className="flex flex-col items-center justify-center py-12 gap-3">
              <div className="w-8 h-8 border-2 border-accent-cyan/30 border-t-accent-cyan rounded-full animate-spin" />
              <p className="text-surface-400 text-sm">Analyzing your session…</p>
            </div>
          ) : aiReview ? (
            <div className="space-y-6">
              <div className="flex items-center gap-2">
                <Sparkles size={18} className="text-accent-cyan" />
                <h3 className="text-white font-semibold">AI Performance Review</h3>
              </div>
              <p className="text-surface-300 text-sm bg-surface-800/50 rounded-xl px-4 py-3 border border-surface-700">{aiReview.overall}</p>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {[
                  { label: 'Commands', value: aiReview.stats.total_commands },
                  { label: 'Errors', value: aiReview.stats.error_commands },
                  { label: 'Hints Used', value: aiReview.stats.hints_used },
                  { label: 'Solved', value: aiReview.stats.solved ? 'Yes' : 'No' },
                ].map(({ label, value }) => (
                  <div key={label} className="bg-surface-800/50 rounded-xl p-3 text-center border border-surface-700">
                    <div className="text-lg font-bold text-white">{value}</div>
                    <div className="text-xs text-surface-500 mt-0.5">{label}</div>
                  </div>
                ))}
              </div>

              <div className="grid md:grid-cols-2 gap-4">
                <div>
                  <h4 className="text-accent-green text-sm font-medium mb-2 flex items-center gap-1.5">
                    <CheckCircle2 size={14} /> Strengths
                  </h4>
                  <ul className="space-y-1.5">
                    {aiReview.strengths.map((s, i) => (
                      <li key={i} className="text-sm text-surface-300 flex items-start gap-2">
                        <span className="text-accent-green mt-0.5 shrink-0">·</span> {s}
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h4 className="text-accent-amber text-sm font-medium mb-2 flex items-center gap-1.5">
                    <AlertCircle size={14} /> Areas to Improve
                  </h4>
                  <ul className="space-y-1.5">
                    {aiReview.improvements.map((s, i) => (
                      <li key={i} className="text-sm text-surface-300 flex items-start gap-2">
                        <span className="text-accent-amber mt-0.5 shrink-0">·</span> {s}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          ) : (
            <div className="p-12 text-center">
              <Sparkles size={32} className="mx-auto text-surface-700 mb-3" />
              <p className="text-surface-500">Could not load review for this session.</p>
            </div>
          )}
        </FixitPanel>
      )}
    </div>
  )
}
