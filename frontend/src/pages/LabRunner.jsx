import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import AfterSolveReview from '../components/lab/AfterSolveReview'
import { useParams, useNavigate, useLocation, Link } from 'react-router-dom'
import api from '../api/client'
import { IS_DESKTOP } from '../desktop/env'
import { labApi } from '../api/labs'
import { ratingsApi } from '../api/ratings'
import { useLabStore } from '../store/labStore'
import { useAuthStore } from '../store/authStore'
import {
  Clock, CheckCircle2, XCircle, Lightbulb, StopCircle,
  ChevronRight, Trophy, Target, Eye, FileText, AlertTriangle, Pause,
  PanelLeftClose, PanelLeftOpen, Sparkles, Timer, Keyboard, ExternalLink, Terminal, Wand2,
  Ticket as TicketIcon, Lock, ChevronDown, ChevronUp, ThumbsUp, ThumbsDown, ArrowLeft,
  Bookmark, BookmarkPlus
} from 'lucide-react'
import toast from 'react-hot-toast'
import { broadcastLabStopped, closeLabChildTabs } from '../utils/labSync'
import { purgeGuestStateForLab } from '../components/vmware/linuxShell'
import { awsSimStorageKey, hardResetAwsSim } from '../components/aws/store/awsStore'
import { ConfirmDialog, useModalA11y } from '../components/ConfirmModal'
import JiraTicketPanel from '../components/JiraTicketPanel'
import ResizeHandle from '../components/layout/ResizeHandle'
import { usePersistentState } from '../hooks/usePersistentState'
import { inPanel, openReplayPanel, openVmwarePanel, openVmwarePanelFromHref } from '../store/sidePanelStore'
import ItsmTicketPanel from '../components/itsm/ItsmTicketPanel'
import ChangeBar from '../components/itsm/ChangeBar'
import { itsmApi } from '../api/itsm'
import { scenarioApi } from '../api/scenarios'
import JiraTicketLink from '../components/JiraTicketLink'
import { useJiraTeamReplyPoll } from '../hooks/useJiraTeamReplyPoll'
import LabTerminal, { scheduleReadySend } from '../components/LabTerminal'
import { LabBackendTerminalStatusBar } from '../components/linux/LinuxTerminalChrome'
import PrimaryLabSim from '../components/lab/PrimaryLabSim'
import LazySimPanel from '../components/lab/LazySimPanel'
import { LabChromeControls } from '../components/lab/LabChromeBar'
import CompanionToolStrip from '../components/lab/CompanionToolStrip'
import CrossTechConsoles, { crossTechConsoles } from '../components/lab/CrossTechConsoles'
import SimErrorBoundary from '../components/SimErrorBoundary'
import {
  resolvePrimarySimFromConsoles,
  consolesInclude,
  hasDedicatedConsoleSlug,
  isKubernetesVmwareScenario,
  companionChipsFromConsoles,
  isTerminalOnlyLab,
  managedCloudOf,
} from '../utils/scenarioConsoles'
import {
  LazyAwsLabOverlay,
  LazyTerraformSimulator,
  LazyAwxSimulator,
  LazyMonitoringSimulator,
  LazyWindowsServerSimulator,
  LazyPeopleSoftSimulator,
  LazyBaremetalSimulator,
  LazyLxdConsole,
  LazyDataDashboardSimulator,
  LazyAgentWorkflowSimulator,
  LazyNmapSimulator,
  LazyWiresharkSimulator,
  LazyCicdPipelineSim,
  LazyDatacenterSimulator,
  LazyAzureConsole,
  LazyGcpConsole,
  LazyCodingIDE,
  LazyPackerWorkspaceIde,
  LazyPromptPlayground,
  LazyVyosConsole,
} from '../components/lab/labSimLoader'
import { isTerraformLab } from '../utils/iacFlavor'
import { resetTerraformAwsLabState } from '../utils/terraformAwsBridge'
import { canOpenCompanionConsole, userHasTechAccess } from '../utils/techAccess'
import { subscriptionApi } from '../api/subscriptions'
import { SimWithTerminal } from '../components/sim/shared'
import SimLabTips from '../components/SimLabTips'
import DevOpsNetworkingSimToolkit from '../components/DevOpsNetworkingSimToolkit'
import SimLabQuickActions from '../components/SimLabQuickActions'
import SimLabWizard from '../components/SimLabWizard'
import LabJourneyStrip from '../components/lab/LabJourneyStrip'
import useLabShortcuts from '../hooks/useLabShortcuts'
import { useIsMobile } from '../hooks/useMediaQuery'
import RuntimeBadge, { labRuntime } from '../desktop/RuntimeBadge'
import LabTopology from '../desktop/LabTopology'
import ExamClock from '../components/ExamClock'
import ReportProblem from '../components/ReportProblem'
import useHintFeedback from '../hooks/useHintFeedback'
import { scenarioTagHaystack } from '../utils/scenarioTags'
import { parseScenarioSections } from '../components/scenarios/ScenarioNarrative'
import { isPromptPlaygroundLab } from '../components/promptlab/promptLabKind'
import { PracticeBanner, PRACTICE_NOTE } from '../components/practice/PracticeLab'
import SolutionText from '../components/lab/SolutionText'
import { labExitPath } from '../utils/labExit'
import { mouseOnly } from '../utils/a11y'

function formatLabTime(seconds) {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`
}

/** After stop/complete, return to the scenario list of the lab's technology. */
function getLabExitPath(sessionOrLab, slugOverride, techSlugRef, scenarioSlugRef) {
  return labExitPath({ sessionOrLab, launchTech: techSlugRef?.current, slug: slugOverride || scenarioSlugRef?.current })
}

/** Isolated timer display — avoids re-rendering the terminal tree every second. */
function LabTimerBadge({ variant = 'desktop' }) {
  const timeRemaining = useLabStore((s) => s.timeRemaining)
  const isTimeLow = timeRemaining < 120 && timeRemaining > 0
  const isTimeCritical = timeRemaining < 60 && timeRemaining > 0
  const untimed = useLabStore((s) => s.untimed)

  if (untimed) {
    // Nothing counts down, so say so once rather than show a frozen clock.
    return variant === 'desktop'
      ? <span className="px-2 py-1 rounded-lg text-xs text-surface-400 border border-surface-700" title="Practice labs have no time limit">Untimed</span>
      : null
  }

  if (variant === 'mobile-bar') {
    return (
      <span className={`text-xs font-mono font-bold ${isTimeCritical ? 'text-accent-red' : 'text-surface-300'}`}>
        {formatLabTime(timeRemaining)}
      </span>
    )
  }

  if (variant === 'mobile-float') {
    return (
      <span className="absolute left-3 top-1 text-[10px] font-mono text-surface-500">
        {formatLabTime(timeRemaining)}
      </span>
    )
  }

  return (
    <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-mono font-bold ${
      isTimeCritical ? 'bg-accent-red/20 text-accent-red border border-accent-red/30 animate-pulse'
      : isTimeLow ? 'bg-accent-amber/10 text-accent-amber border border-accent-amber/20'
      : 'bg-surface-800 text-surface-300 border border-surface-700'
    }`}>
      <Timer size={13} />
      {formatLabTime(timeRemaining)}
    </div>
  )
}

function guidedCommandSet(scenario = {}) {
  const tech = (scenario.technology?.slug || '').toLowerCase()
  const sim = (scenario.simulation_type || '').toLowerCase()
  const slug = (scenario.slug || '').toLowerCase()
  const hay = `${tech} ${sim} ${slug}`
  if (/docker/.test(hay)) return ['docker ps -a', 'docker logs <container>', 'docker inspect <container>']
  if (/kubernetes|k8s/.test(hay)) return ['kubectl get pods -A', 'kubectl describe pod <pod> -n <ns>', 'kubectl logs <pod> -n <ns>']
  if (/terraform/.test(hay)) return ['terraform validate', 'terraform plan', 'terraform apply']
  if (/ansible|awx/.test(hay)) return ['ansible-inventory --list', 'ansible-playbook --check site.yml', 'ansible-playbook site.yml']
  if (/windows|win-/.test(hay)) return ['Get-Service', 'Get-EventLog -LogName System -Newest 20', 'Test-NetConnection <host> -Port <port>']
  if (/grafana|prometheus|monitoring/.test(hay)) return ['up', 'up == 0', 'sum by(job)(up)']
  if (/network|dns|mtu/.test(hay)) return ['ip addr', 'ip route', 'ping -c 3 <host>', 'dig <name>']
  return ['pwd', 'ls -la', 'systemctl status <service>', 'journalctl -xe --no-pager']
}

function repeatsTitle(step) {
  const plain = (text) => String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
  return plain(step.expected_output) === plain(step.title)
}

function buildGuidedSteps(scenario = {}) {
  const authored = scenario.guided_mode?.enabled && Array.isArray(scenario.guided_mode?.steps)
    ? scenario.guided_mode.steps
    : []
  if (authored.length > 0) {
    return authored.map((s, i) => ({
      title: s.title || `Guided step ${i + 1}`,
      icon: i === 0 ? Eye : i === authored.length - 1 ? CheckCircle2 : Target,
      accent: i === authored.length - 1 ? 'text-accent-green' : 'text-accent-cyan',
      body: s.instruction || s.explanation || 'Complete this step before moving on.',
      commands: s.command && !String(s.command).startsWith('#') ? [String(s.command)] : [],
      actions: [
        s.command && !String(s.command).startsWith('#') ? `Run: ${s.command}` : null,
        // Many generated steps carry their own title as the expected result; printing it again says nothing.
        s.expected_output && !repeatsTitle(s) ? (s.task ? `Done when: ${s.expected_output}` : `Expected evidence: ${s.expected_output}`) : null,
        s.explanation || null,
      ].filter(Boolean),
      verifyLabel: s.task ? 'Check this task' : (s.expected_output ? 'I saw this evidence' : 'Mark step done'),
    }))
  }

  // A series lab's first objective only names the whole ticket; it is not a piece of work of its own.
  const objectives = (Array.isArray(scenario.objectives) ? scenario.objectives : [])
    .filter((objective) => !String(objective).startsWith('Close this ticket in full: '))
  const commands = guidedCommandSet(scenario)
  const techName = scenario.technology?.name || 'this technology'
  const parsed = parseScenarioSections(scenario.description || '')
  const briefing = parsed
    ? [parsed.symptom || parsed.symptoms, parsed.environment].filter(Boolean).join('\n\n')
    : (scenario.initial_state || scenario.description || '')
  const objectiveSteps = objectives.map((objective, i) => ({
    title: `Work objective ${i + 1}`,
    icon: Target,
    accent: 'text-accent-cyan',
    body: typeof objective === 'string' ? objective : JSON.stringify(objective),
    commands: [],
    actions: [
      'Read the objective carefully and identify the service, file, host, or UI area involved.',
      `Use the ${techName} inspection commands/UI first; do not change anything until you have evidence.`,
      'Make the smallest change that satisfies the objective, then re-run the same inspection command.',
    ],
    verifyLabel: 'I completed this objective',
  }))
  return [
    {
      title: 'Incident briefing',
      icon: Eye,
      accent: 'text-accent-cyan',
      body: briefing || 'Understand the incident, the affected system, and what success should look like.',
      commands: [],
      actions: [
        'Read the Jira ticket and scenario briefing.',
        'Identify whether the work belongs in the terminal, the technology console, or both.',
        'Note the expected healthy state before changing anything.',
      ],
      verifyLabel: 'I understand the incident',
    },
    {
      title: 'Inspect the environment',
      icon: Terminal,
      accent: 'text-accent-amber',
      body: 'Collect baseline evidence before attempting a fix.',
      commands,
      actions: commands.map((cmd) => `Try: ${cmd}`),
      verifyLabel: 'I collected baseline evidence',
    },
    ...objectiveSteps,
    {
      title: 'Verify and check',
      icon: CheckCircle2,
      accent: 'text-accent-green',
      body: 'Confirm the fix with evidence before using Check Solution.',
      commands: commands.slice(0, 2),
      actions: [
        'Re-run the same checks from the inspection step and confirm the unhealthy signal changed.',
        'If this lab has a technology console, refresh it and confirm the UI now reflects the repaired state.',
        'Click Check Solution. If it fails, use the failed-objective feedback to return to the matching step.',
      ],
      verifyLabel: 'Run Check Solution',
    },
  ]
}

function commandFromAction(action = '') {
  const raw = String(action)
  const match = raw.match(/^(Try|Run):\s*(.+)$/i)
  return match ? match[2].trim() : ''
}

function hintTitleForOrder(order) {
  if (order === 1) return 'Hint 1: Where to look'
  if (order === 2) return 'Hint 2: Step-by-step guide'
  if (order === 3) return 'Hint 3: Full solution'
  return `Hint ${order}`
}

function hintSubtitleForOrder(order) {
  if (order === 1) return 'Investigation strategy, no spoilers'
  if (order === 2) return 'Diagnostic steps and reasoning'
  if (order === 3) return 'Exact fix plus verification'
  return 'Additional guidance'
}

// Mirrors hint_cost() in backend/apps/labs/completion.py, used only when the API sent no tiers.
function hintCost(order) {
  return order <= 3 ? [0, 25, 50][order - 1] : 10
}

function normalizeHintTiers(hints) {
  if (Array.isArray(hints?.tiers) && hints.tiers.length > 0) return hints.tiers
  const total = hints?.total_hints || hints?.revealed?.length || 0
  const revealedByOrder = new Map((hints?.revealed || []).map((h) => [h.order, h]))
  return Array.from({ length: total }, (_, idx) => {
    const order = idx + 1
    const revealed = revealedByOrder.get(order)
    return {
      order,
      label: hintTitleForOrder(order),
      title: hintSubtitleForOrder(order),
      content: revealed?.content || '',
      penalty: revealed?.penalty ?? hintCost(order),
      xp_cost: hintCost(order),
      revealed: Boolean(revealed),
      unlocked: order <= ((hints?.hints_used || 0) + 1),
      locked: order > ((hints?.hints_used || 0) + 1),
    }
  })
}

function HintTierCard({ tier, collapsed, feedback, onCollapse, onReveal, onFeedback }) {
  const revealed = Boolean(tier.revealed)
  const locked = Boolean(tier.locked || !tier.unlocked)
  const xpCost = tier.xp_cost ?? tier.penalty ?? 0
  return (
    <div className={`rounded-xl border p-3 transition-all ${
      revealed
        ? 'bg-surface-800 border-accent-amber/20'
        : locked
          ? 'bg-surface-900/60 border-surface-800 opacity-75'
          : 'bg-accent-amber/5 border-accent-amber/25'
    }`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2 min-w-0">
          <div className={`mt-0.5 rounded-lg p-1.5 ${revealed ? 'bg-accent-amber/15' : 'bg-surface-800'}`}>
            {locked ? <Lock size={13} className="text-surface-500" /> : <Lightbulb size={13} className="text-accent-amber" />}
          </div>
          <div className="min-w-0">
            <p className={`text-xs font-semibold ${locked ? 'text-surface-500' : 'text-accent-amber'}`}>
              {tier.label || hintTitleForOrder(tier.order)}
            </p>
            <p className="text-[11px] text-surface-500 mt-0.5">{tier.title || hintSubtitleForOrder(tier.order)}</p>
          </div>
        </div>
        <span className={`shrink-0 text-[10px] rounded-full px-2 py-0.5 border ${
          xpCost ? 'text-accent-amber border-accent-amber/30 bg-accent-amber/10' : 'text-accent-green border-accent-green/30 bg-accent-green/10'
        }`}>
          {xpCost ? `-${xpCost} XP` : 'Free'}
        </span>
      </div>

      {revealed ? (
        <>
          {!collapsed && (
            <p className="mt-3 text-sm text-surface-300 leading-relaxed whitespace-pre-wrap">{tier.content}</p>
          )}
          <div className="mt-3 flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => onCollapse(tier.order)}
              className="text-[11px] text-surface-500 hover:text-surface-300 flex items-center gap-1"
            >
              {collapsed ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
              {collapsed ? 'Expand' : 'Collapse'}
            </button>
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] text-surface-600">Helpful?</span>
              <button
                type="button"
                onClick={() => onFeedback(tier.order, 'up')}
                className={`p-1 rounded ${feedback === 'up' ? 'text-accent-green bg-accent-green/10' : 'text-surface-500 hover:text-accent-green'}`}
                aria-label={`Mark hint ${tier.order} helpful`}
              >
                <ThumbsUp size={12} />
              </button>
              <button
                type="button"
                onClick={() => onFeedback(tier.order, 'down')}
                className={`p-1 rounded ${feedback === 'down' ? 'text-accent-red bg-accent-red/10' : 'text-surface-500 hover:text-accent-red'}`}
                aria-label={`Mark hint ${tier.order} not helpful`}
              >
                <ThumbsDown size={12} />
              </button>
            </div>
          </div>
        </>
      ) : (
        <button
          type="button"
          disabled={locked}
          onClick={onReveal}
          className={`mt-3 w-full py-2 rounded-lg text-xs font-semibold transition-all ${
            locked
              ? 'bg-surface-800 text-surface-600 cursor-not-allowed'
              : 'bg-accent-amber/10 text-accent-amber border border-accent-amber/20 hover:bg-accent-amber/20'
          }`}
        >
          {locked ? 'Unlock previous hint first' : `Reveal ${tier.label || hintTitleForOrder(tier.order)}`}
        </button>
      )}
    </div>
  )
}

// The desktop engine grants unlimited extensions; the daily cap is a hosted-service rule.
const EXTENSION_CAP = import.meta.env.VITE_DESKTOP ? Infinity : 2

export default function LabRunner() {
  const { sessionId } = useParams()
  const navigate = useNavigate()
  const startTimer = useLabStore((s) => s.startTimer)
  const stopTimer = useLabStore((s) => s.stopTimer)
  const clearSession = useLabStore((s) => s.clearSession)
  const untimed = useLabStore((s) => s.untimed)
  const setUntimed = useLabStore((s) => s.setUntimed)
  const [pausing, setPausing] = useState(false)

  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(true)
  const [provisioning, setProvisioning] = useState(false)
  const [provisioningStep, setProvisioningStep] = useState(0)
  const [provisioningElapsed, setProvisioningElapsed] = useState(0)
  const [provisioningStuck, setProvisioningStuck] = useState(false)
  const [isCloudLab, setIsCloudLab] = useState(false)
  const [validating, setValidating] = useState(false)
  const [validationResult, setValidationResult] = useState(null)
  const [browserHintsOpen, setBrowserHintsOpen] = useState(false)
  const [hints, setHints] = useState({ revealed: [], tiers: [], next_available: false, total_hints: 0, hints_used: 0, interview_mode: false })
  const [interviewMode, setInterviewMode] = useState(false)
  const [failedValidationCount, setFailedValidationCount] = useState(0)
  const [collapsedHints, setCollapsedHints] = useState({})
  const { feedback: hintFeedback, mark: markHintFeedback, seed: seedHintFeedback } = useHintFeedback(sessionId)
  // Lab panel: open on a desktop-sized window so the task is visible; choice and width are remembered.
  const [sidebarOpen, setSidebarOpen] = usePersistentState(
    'fixitlab_lab_panel_open', typeof window !== 'undefined' && window.innerWidth >= (IS_DESKTOP ? 768 : 1024))
  const [panelWidth, setPanelWidth] = usePersistentState('fixitlab_lab_panel_width', 340)
  const isMobile = useIsMobile()
  const [sidebarTab, setSidebarTab] = useState('instructions') // instructions | guided | hints | result
  const [guidedStep, setGuidedStep] = useState(0)
  const [guidedDone, setGuidedDone] = useState({})
  const [showStopConfirm, setShowStopConfirm] = useState(false)
  const [stopping, setStopping] = useState(false)
  // Same-tab BroadcastChannel delivers lab_stopped to THIS tab too — ignore
  // while we are mid-stop so we do not navigate before cloud teardown finishes.
  const stoppingRef = useRef(false)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const shortcutsPanelRef = useModalA11y(showShortcuts, () => setShowShortcuts(false))
  const [terminalFullscreen, setTerminalFullscreen] = useState(false)
  // Feature: Lab time extension
  const [extending, setExtending] = useState(false)
  const [extensionsUsed, setExtensionsUsed] = useState(0)
  // Feature: Ask AI coaching hint
  const [aiHint, setAiHint] = useState(null)
  const [aiHintLoading, setAiHintLoading] = useState(false)
  const [aiCreditsRemaining, setAiCreditsRemaining] = useState(null)
  // Bookmarking existed on Scenarios / ScenarioDetail / Dashboard but not on the
  // lab surface, which is exactly where a learner decides "I want to come back
  // to this one" (audit L2339). Seeded from the scenario payload when the
  // serializer carries it; the toggle response is authoritative after that.
  const [bookmarked, setBookmarked] = useState(false)
  const [bookmarking, setBookmarking] = useState(false)
  // Whether this session actually has a terminal recording worth replaying.
  // SessionReplay is only linked from LabHistory today (audit L2324), but it
  // cannot be linked unconditionally at completion: the backend's replay
  // endpoint get_or_creates an EMPTY SessionRecording for any session that
  // never recorded one, so every GUI-simulator lab returns `events: []` and a
  // blanket link would send half of all learners to an empty page. Probed once
  // on completion; the link renders only on a non-empty recording.
  const [replayAvailable, setReplayAvailable] = useState(false)
  // Feature: Scenario star rating
  const [hasRated, setHasRated] = useState(false)
  const [rating, setRating] = useState(0)
  const [ratingHover, setRatingHover] = useState(0)
  const [ratingSubmitting, setRatingSubmitting] = useState(false)
  const [jiraComments, setJiraComments] = useState([])
  const [, setJiraActivity] = useState([])
  const [jiraTicket, setJiraTicket] = useState(null)
  const [jiraTransitioning, setJiraTransitioning] = useState(false)
  const { pending: jiraPendingReply, startPendingPoll: startJiraReplyPoll } = useJiraTeamReplyPoll()
  // ── ITSM (ServiceNow-style) ticket state ──
  const [itsmTicket, setItsmTicket] = useState(null)
  const [itsmMeta, setItsmMeta] = useState(null)
  const [itsmConfig, setItsmConfig] = useState(null)
  const [itsmBusy, setItsmBusy] = useState(false)
  const [closingIn, setClosingIn] = useState(null)
  const [terminalHost, setTerminalHost] = useState('primary')
  const [showSimWizard, setShowSimWizard] = useState(false)
  // Grafana/Prometheus simulator overlay (opened from the lab toolbar button).
  const [showMonitoringSim, setShowMonitoringSim] = useState(false)
  // Nmap + Wireshark simulator overlays (opened from the lab toolbar buttons).
  const [showNmapSim, setShowNmapSim] = useState(false)
  const [showWiresharkSim, setShowWiresharkSim] = useState(false)
  // Data Science dashboard simulator overlay (opened from the lab toolbar button).
  const [showDataDashboardSim, setShowDataDashboardSim] = useState(false)
  // AI Agent / Workflow simulator overlay (opened from the lab toolbar button).
  const [showAgentSim, setShowAgentSim] = useState(false)
  // Windows Server GUI simulator overlay (opened from the lab toolbar button).
  const [showWindowsSim, setShowWindowsSim] = useState(false)
  const [showPeopleSoftSim, setShowPeopleSoftSim] = useState(false)
  const [showAwxSim, setShowAwxSim] = useState(false)
  const awxIsPrimaryRef = useRef(false)
  const [showTerraformSim, setShowTerraformSim] = useState(false)
  const [showAwsSim, setShowAwsSim] = useState(false)
  const [showCicdSim, setShowCicdSim] = useState(false)
  const [showAzureSim, setShowAzureSim] = useState(false)
  const [showGcpSim, setShowGcpSim] = useState(false)
  const [simTerminalOpen, setSimTerminalOpen] = useState(false)
  const [showBaremetalSim, setShowBaremetalSim] = useState(false)
  const [showLxdSim, setShowLxdSim] = useState(false)
  const [showDatacenterSim, setShowDatacenterSim] = useState(false)
  const [showPackerSim, setShowPackerSim] = useState(false)
  const [showVyosSim, setShowVyosSim] = useState(false)
  // The console of a cross-technology lab that is open over the terminal.
  const [crossConsole, setCrossConsole] = useState(null)
  const closeCrossConsole = useCallback(() => setCrossConsole(null), [])
  // Bumped by the sim error-boundary "Reset saved state" action to force a
  // clean remount of the primary simulator subtree after re-seeding its store.
  const [simResetNonce, setSimResetNonce] = useState(0)
  // Companion console entitlement (VMware / Datacenter) — fetched once per lab.
  const [techSubs, setTechSubs] = useState(null)
  const [mobileInput, setMobileInput] = useState('')
  const [showMobileInput, setShowMobileInput] = useState(false)
  const terminalRefs = useRef({})
  const [terminalReady, setTerminalReady] = useState({})
  const pendingSendRef = useRef({})
  const sendCancelRef = useRef({})
  const [sshClientTarget, setSshClientTarget] = useState(null)

  // A LabTerminal reports readiness (backend shell_ready or the sim/cloud
  // fallback timer). Record it per-host and flush any command that was queued
  // while that host's terminal was still spinning up its xterm/WebSocket.
  const handleTerminalReady = useCallback((hostKey) => {
    setTerminalReady((prev) => (prev[hostKey] ? prev : { ...prev, [hostKey]: true }))
    const pending = pendingSendRef.current[hostKey]
    if (pending) {
      // Stop the polling loop first so it can't also fire a (spurious) error.
      sendCancelRef.current[hostKey]?.()
      delete sendCancelRef.current[hostKey]
      delete pendingSendRef.current[hostKey]
      const term = terminalRefs.current[hostKey]
      if (term?.sendCommand?.(pending)) {
        toast.success(`Sent: ${pending.split('\n')[0].slice(0, 42)}`, { duration: 2000 })
      }
    }
  }, [])

  const TOAST = {}

  const labChannelRef = useRef(null)  // BroadcastChannel for cross-tab sync
  const idleResetRef = useRef(null)
  const closeTimerRef = useRef(null)
  const closeCountdownRef = useRef(null)
  // Always-fresh technology slug so cross-tab / async handlers can route back to
  // the right technology page without re-subscribing on every session change.
  // Seed it from the launch-time slug (passed via router state by the launcher)
  // so completion redirects work even for sessions whose detail payload never
  // populated technology (simulation / coding / cross-tech labs).
  const techSlugRef = useRef(useLocation().state?.techSlug || '')
  const scenarioSlugRef = useRef(useLocation().state?.scenarioSlug || '')

  const LAB_CLOSE_SECONDS = 10

  const cleanupLabResources = useCallback(() => {
    if (sessionId) {
      closeLabChildTabs(sessionId)
      purgeGuestStateForLab(sessionId)
    }
    clearSession()
    stopTimer()
  }, [clearSession, stopTimer, sessionId])

  const scheduleLabClose = useCallback((result, slug) => {
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current)
    if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)

    setClosingIn(LAB_CLOSE_SECONDS)
    toast(`Lab is closing in ${LAB_CLOSE_SECONDS} seconds…`, { icon: '⏳', duration: LAB_CLOSE_SECONDS * 1000, ...TOAST })

    closeCountdownRef.current = setInterval(() => {
      setClosingIn(prev => (prev != null && prev > 1 ? prev - 1 : prev))
    }, 1000)

    closeTimerRef.current = setTimeout(() => {
      if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)
      setClosingIn(null)
      cleanupLabResources()
      const sc = session?.scenario || session?.scenario_detail || {}
      const dest = getLabExitPath(session, slug || sc.slug, techSlugRef, scenarioSlugRef)
      navigate(dest, {
        state: {
          labCompleted: true,
          score: result?.score,
          scenarioTitle: sc.title,
        },
      })
    }, LAB_CLOSE_SECONDS * 1000)
  }, [LAB_CLOSE_SECONDS, cleanupLabResources, navigate, session])

  useEffect(() => () => {
    if (closeTimerRef.current) clearTimeout(closeTimerRef.current)
    if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)
  }, [])

  useEffect(() => {
    setGuidedStep(0)
    setGuidedDone({})
    setReplayAvailable(false)
  }, [sessionId])

  // Seed the bookmark pip from whatever the session payload carries. The lab
  // session serializer does not always include is_bookmarked, so absent means
  // "show unbookmarked" — toggling still writes the correct server-side state
  // because the endpoint is a get_or_create/delete toggle keyed on (user, scenario).
  useEffect(() => {
    const sc = session?.scenario_detail || session?.scenario
    if (sc && typeof sc.is_bookmarked === 'boolean') setBookmarked(sc.is_bookmarked)
  }, [session])

  // Probe the recording once the lab is graded, so the result panel can offer a
  // replay link ONLY when there is something to replay. Failure is silent and
  // simply hides the link — an unreachable review tool is a far better outcome
  // than a link to an empty player (audit L2324).
  useEffect(() => {
    if (!validationResult || !sessionId) return
    let active = true
    labApi.getSessionReplay(sessionId)
      .then((data) => {
        if (active) setReplayAvailable((data?.events?.length || 0) > 0)
      })
      .catch(() => { if (active) setReplayAvailable(false) })
    return () => { active = false }
  }, [validationResult, sessionId])

  // Terraform IDE / Packer / companions → open overlay in this lab (mutual exclusion).
  useEffect(() => {
    const onOpen = (ev) => {
      const kind = ev?.detail?.kind
      if (!kind) return
      // Close every companion first so AWX/VyOS/MAAS never stack or hide each other.
      setShowBaremetalSim(false)
      setShowLxdSim(false)
      setShowAwsSim(false)
      setShowAzureSim(false)
      setShowGcpSim(false)
      setShowDatacenterSim(false)
      setShowAwxSim(false)
      setShowPackerSim(false)
      setShowVyosSim(false)
      setShowTerraformSim(false)
      if (kind === 'baremetal' || kind === 'maas') setShowBaremetalSim(true)
      else if (kind === 'lxd') setShowLxdSim(true)
      else if (kind === 'aws') setShowAwsSim(true)
      else if (kind === 'azure') setShowAzureSim(true)
      else if (kind === 'gcp') setShowGcpSim(true)
      else if (kind === 'datacenter') setShowDatacenterSim(true)
      else if (kind === 'awx') setShowAwxSim(true)
      else if (kind === 'packer') setShowPackerSim(true)
      else if (kind === 'vyos') setShowVyosSim(true)
      else if (kind === 'terraform') setShowTerraformSim(true)
    }
    window.addEventListener('fixitlab:open-companion', onOpen)
    return () => window.removeEventListener('fixitlab:open-companion', onOpen)
  }, [])

  // Companion console entitlement (VMware / Datacenter) — revenue lock.
  useEffect(() => {
    let cancelled = false
    subscriptionApi.getMySubscriptions()
      .then((data) => {
        if (!cancelled) setTechSubs(data || { subscriptions: [], complimentary_access: false })
      })
      .catch(() => {
        if (!cancelled) setTechSubs({ subscriptions: [], complimentary_access: false })
      })
    return () => { cancelled = true }
  }, [sessionId])

  // Keyboard shortcuts
  const toggleHints = useCallback(() => {
    setSidebarTab('hints')
    setSidebarOpen(prev => {
      if (sidebarTab === 'hints') return !prev
      return true
    })
  }, [sidebarTab])

  useLabShortcuts({
    onValidate: () => { if (!validating && !validationResult?.passed) handleValidate() },
    onToggleHints: toggleHints,
    onToggleSidebar: () => setSidebarOpen(p => !p),
    disabled: loading,
  })

  // Single-key shortcuts: V, H, F, R, ?
  useEffect(() => {
    if (loading) return
    const handleKey = (e) => {
      // Skip when focus is on a text input or textarea
      const tag = document.activeElement?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea' || document.activeElement?.isContentEditable) return
      switch (e.key) {
        case 'v':
        case 'V':
          if (!validating && !validationResult?.passed) handleValidate()
          break
        case 'h':
        case 'H':
          toggleHints()
          break
        case 'f':
        case 'F':
          setTerminalFullscreen(p => {
            const next = !p
            setSidebarOpen(next ? false : true)
            return next
          })
          break
        case 'r':
        case 'R':
          // Reset timer display: restart the visible countdown from current remaining
          // (We call startTimer with the current value to re-render the badge)
          break
        case '?':
          setShowShortcuts(p => !p)
          break
        default:
          break
      }
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [loading, validating, validationResult, toggleHints])

  // ── Cross-tab sync: detect when lab is stopped/expired from another tab ──
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return

    const channel = new BroadcastChannel(`fixitlab_lab_sync_${sessionId || 'global'}`)
    labChannelRef.current = channel

    channel.onmessage = (event) => {
      const { type, sessionId: stoppedId, reason, closingDelayMs } = event.data || {}
      if (type === 'lab_activity' && stoppedId === sessionId) {
        idleResetRef.current?.()
        return
      }
      if (type === 'lab_stopped' && stoppedId === sessionId) {
        // User-initiated stop on this tab owns navigation after teardown.
        if (stoppingRef.current) return
        const finish = () => {
          cleanupLabResources()
          const msg = reason === 'completed' ? 'Lab completed in another tab!'
            : reason === 'expired' ? 'Lab time expired!'
            : 'Lab was stopped in another tab'
          toast(msg, { icon: '🔄', duration: 4000, ...TOAST })
          navigate(getLabExitPath(null, '', techSlugRef, scenarioSlugRef))
        }
        if (reason === 'completed' && closingDelayMs > 0) {
          toast(`Lab completed — closing in ${Math.ceil(closingDelayMs / 1000)}s…`, { icon: '✅', duration: closingDelayMs, ...TOAST })
          setTimeout(finish, closingDelayMs)
          return
        }
        finish()
      }
    }

    return () => {
      channel.close()
      labChannelRef.current = null
    }
  }, [sessionId, cleanupLabResources, navigate])

  // ── Background status poll (every 30s) — detect server-side termination ──
  useEffect(() => {
    if (!session) return
    let cancelled = false

    const pollInterval = setInterval(async () => {
      if (cancelled || stoppingRef.current) return
      try {
        const lab = await labApi.getSessionStatus(sessionId)
        if (cancelled || stoppingRef.current) return
        if (lab.status === 'TERMINATED' || lab.status === 'EXPIRED' || lab.status === 'FAILED' || lab.status === 'COMPLETED') {
          cleanupLabResources()
          const msg = lab.status === 'COMPLETED' ? 'Lab completed!'
            : lab.status === 'EXPIRED' ? 'Lab time expired!'
            : 'Lab session ended'
          toast(msg, { icon: lab.status === 'COMPLETED' ? '✅' : '⏰', duration: 4000, ...TOAST })
          navigate(getLabExitPath(lab, lab.scenario?.slug, techSlugRef, scenarioSlugRef), {
            state: lab.status === 'COMPLETED'
              ? { labCompleted: true, scenarioTitle: lab.scenario?.title }
              : undefined,
          })
        }
      } catch {
        // Ignore polling errors — don't disrupt the user
      }
    }, 30000) // every 30 seconds

    return () => {
      cancelled = true
      clearInterval(pollInterval)
    }
  }, [session, sessionId])

  // Load session info — poll if still provisioning
  useEffect(() => {
    let pollTimer = null
    let cancelled = false
    let elapsedCounter = 0
    let networkErrors = 0

    const loadSession = async () => {
      try {
        // Use lightweight single-session endpoint instead of fetching all sessions
        let lab = await labApi.getSessionStatus(sessionId)
        if (cancelled) return
        networkErrors = 0

        // Opening a paused lab resumes it.
        if (lab?.paused) {
          try {
            await labApi.resumeLab(sessionId)
          } catch (err) {
            toast.error(err?.response?.data?.error || 'The lab could not be resumed.', { duration: 10000, ...TOAST })
            navigate(getLabExitPath(lab, lab.scenario?.slug, techSlugRef, scenarioSlugRef))
            return
          }
          lab = { ...lab, paused: false }
          if (cancelled) return
        }

        if (!lab) {
          toast.error('Lab session not found')
          navigate(getLabExitPath(null, '', techSlugRef, scenarioSlugRef))
          return
        }

        if (lab.status === 'PROVISIONING') {
          setProvisioning(true)
          // Desktop labs always run locally, whatever provider the scenario names.
          const cloud = !IS_DESKTOP && (lab.provider === 'aws_ec2' || lab.provider === 'digitalocean')
          setIsCloudLab(cloud)
          elapsedCounter += 3
          setProvisioningElapsed(elapsedCounter)
          const timeoutSec = cloud ? 300 : 120
          if (elapsedCounter >= timeoutSec) {
            setProvisioningStuck(true)
          }
          // For cloud labs, advance steps more slowly (they take 60-90s)
          if (cloud) {
            setProvisioningStep(prev => {
              if (prev === 0) return 1
              if (prev === 1 && elapsedCounter > 15) return 2
              if (prev === 2 && elapsedCounter > 40) return 3
              if (prev === 3 && elapsedCounter > 70) return 4
              return prev
            })
          } else {
            setProvisioningStep(prev => Math.min(prev + 1, 3))
          }
          pollTimer = setTimeout(loadSession, 3000) // poll every 3s
        } else if (lab.status === 'RUNNING') {
          setProvisioning(false)
          // Build session object compatible with the rest of the component
          // The status endpoint returns scenario as nested object
          const sessionData = {
            id: lab.id,
            status: lab.status,
            provider: lab.provider,
            ssh_host: lab.ssh_host,
            instance_id: lab.instance_id,
            container_id: lab.container_id,
            time_remaining: lab.time_remaining,
            duration_limit: lab.duration_limit,
            started_at: lab.started_at,
            score: lab.score,
            hints_used: lab.hints_used,
            validation_passed: lab.validation_passed,
            scenario: lab.scenario,
            scenario_detail: lab.scenario,
            jira_issue_key: lab.jira_issue_key || '',
            jira_issue_url: lab.jira_issue_url || '',
            lab_hosts: lab.lab_hosts || [],
            host_platform: lab.host_platform || lab.lab_hosts?.[0]?.host_platform || '',
            hosted_as: lab.hosted_as || lab.lab_hosts?.[0]?.hosted_as || '',
          }
          setSession(sessionData)

          // Redirect pure VMware labs to the dedicated vSphere simulator
          // UI. Cross-technology labs are NOT redirected — they open the Linux
          // terminal and merely surface an "Open VMware" link (handled below), since
          // the fix happens in the terminal after the VMware-side hardware change.
          const isCrossTech = Boolean(lab.scenario?.cross_technology) || crossTechConsoles(lab.scenario).length > 0
            || isTerminalOnlyLab(lab.scenario)
          if (!isCrossTech && (lab.scenario?.simulation_type === 'vmware' || lab.scenario?.technology?.slug === 'vmware')) {
            // replace:false so browser Back can leave the fullscreen login gate
            // (audit §H1 — replace:true stranded learners who could not guess SSO).
            navigate(`/vmware-sim?session=${sessionId}&scenario=${lab.scenario?.slug || ''}`, { replace: false })
            return
          }

          if (lab.jira_issue_key && lab.scenario?.id) {
            import('../api/jira').then(({ jiraApi }) =>
              jiraApi.getScenarioTicket(lab.scenario.id, { details: 1 })
                .then(res => {
                  setJiraComments(res.data?.recent_comments || [])
                  setJiraActivity(res.data?.activity || [])
                  if (res.data?.ticket) setJiraTicket(res.data.ticket)
                })
                .catch(() => { setJiraComments([]); setJiraActivity([]); setJiraTicket(null) })
            )
          }

          // ── ITSM (ServiceNow-style) ticket — open it on first load so the
          // panel has a parent ticket to raise sub-tickets from. Bound to this
          // session so a Storage sub-ticket's disk hot-add hits the right sim.
          if (lab.scenario?.itsm_enabled && lab.scenario?.id) {
            itsmApi.getMeta().then(r => setItsmMeta(r.data)).catch(() => {})
            itsmApi.ensureScenarioTicket(lab.scenario.id, sessionId)
              .then(res => { setItsmTicket(res.data?.ticket || null); setItsmConfig(res.data?.config || null) })
              .catch(() => {
                // Subscription-gated or disabled — leave the panel empty.
                setItsmTicket(null)
              })
          }

          setUntimed(Boolean(lab.untimed))
          if (lab.time_remaining > 0 && !lab.untimed) {
            const expireForSession = sessionId
            startTimer(lab.time_remaining, async () => {
              // Guard: never stop/redirect if the user already moved to another lab.
              const liveId = useLabStore.getState().timerSessionId
              if (liveId && liveId !== expireForSession) return

              toast('Lab time completed! The environment is being terminated.', { icon: '⏰', duration: 6000, ...TOAST })

              try {
                await labApi.stopLab(expireForSession)
              } catch (e) {
                console.warn('Failed to stop expired lab:', e)
              }

              clearSession()
              stopTimer()

              // Broadcast to other tabs that this lab expired
              broadcastLabStopped(expireForSession, 'expired')
              closeLabChildTabs(expireForSession)
              if (labChannelRef.current) {
                labChannelRef.current.postMessage({ type: 'lab_stopped', sessionId: expireForSession, reason: 'expired' })
              }

              // Redirect to scenarios page after brief delay
              setTimeout(() => {
                navigate(getLabExitPath(lab, lab.scenario?.slug, techSlugRef, scenarioSlugRef), {
                  state: { labExpired: true, scenarioTitle: lab.scenario?.title }
                })
              }, 2000)
            }, expireForSession)
          }
          setLoading(false)
        } else if (lab.status === 'FAILED') {
          setProvisioning(false)
          setLoading(false)
          const msg = lab.error_message || lab.provision_error || 'Server failed to launch. Please try again.'
          toast.error(msg)
          navigate(`/scenarios/${lab.scenario?.slug || ''}`)
        } else {
          // TERMINATED, etc.
          toast.error(`Lab session ended (${lab.status.toLowerCase()})`)
          navigate(getLabExitPath(lab, lab.scenario?.slug, techSlugRef, scenarioSlugRef))
        }
      } catch (err) {
        if (!cancelled) {
          console.error(err)
          // If session not found (404), redirect
          if (err.response?.status === 404) {
            toast.error('Lab session not found')
            navigate(getLabExitPath(null, '', techSlugRef, scenarioSlugRef))
            return
          }
          networkErrors += 1
          if (networkErrors >= 3) {
            toast.error('Connection issue — retrying lab status…', { id: 'lab-provision-net' })
          }
          pollTimer = setTimeout(loadSession, 5000)
        }
      }
    }

    loadSession()
    labApi.getHints(sessionId).then((data) => {
      setHints(data)
      setInterviewMode(!!data.interview_mode)
      seedHintFeedback(data.tiers)
    }).catch(console.error)

    return () => {
      cancelled = true
      if (pollTimer) clearTimeout(pollTimer)
      stopTimer()
    }
  }, [sessionId])


  // Auto-terminate lab on tab close / navigate away
  useEffect(() => {
    // Not in the desktop app: Electron cancels the close without asking, so the window and Quit
    // would silently do nothing while a lab is running. The local lab survives a restart anyway.
    if (!session || IS_DESKTOP) return

    const handleBeforeUnload = (e) => {
      // Only show a warning dialog — do NOT send stopLab here.
      // beforeunload fires on BOTH reload and tab close, and we
      // don't want to kill the EC2 instance on a simple page refresh.
      // The lab stays alive and user can reconnect after reload.
      // Actual cleanup happens via:
      //   - Explicit "Stop Lab" button
      //   - 30-minute idle timeout (below)
      //   - Celery cleanup task (stuck PROVISIONING > 10 min, expired labs)
      e.preventDefault()
      e.returnValue = 'Your lab session is running. Are you sure you want to leave?'
    }

    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [session, sessionId])

  // Idle timeout: auto-terminate after 30 minutes of no terminal input
  useEffect(() => {
    // Not on the learner's own computer: a break or a read of the docs must not end the lab.
    if (!session || IS_DESKTOP) return

    const IDLE_TIMEOUT = 30 * 60 * 1000 // 30 minutes
    let idleTimer = null

    const resetIdleTimer = () => {
      if (idleTimer) clearTimeout(idleTimer)
      idleTimer = setTimeout(async () => {
        toast('Lab terminated due to 30 minutes of inactivity.', { icon: '⏰', duration: 8000, ...TOAST })
        try {
          await labApi.stopLab(sessionId)
        } catch (err) {
          // Keep tearing down locally either way — the server-side idle reaper
          // will collect the session. But log it: a stopLab that always fails
          // here means sessions are leaking, and swallowing it hid that.
          console.warn('[fixitlab] idle stopLab failed; continuing teardown:', err)
        }
        clearSession()
        stopTimer()
        broadcastLabStopped(sessionId, 'idle')
        closeLabChildTabs(sessionId)
        navigate(getLabExitPath(session, '', techSlugRef, scenarioSlugRef))
      }, IDLE_TIMEOUT)
    }
    idleResetRef.current = resetIdleTimer

    // Reset timer on any user interaction
    const events = ['keydown', 'mousedown', 'mousemove', 'touchstart', 'scroll']
    events.forEach(e => window.addEventListener(e, resetIdleTimer, { passive: true }))
    resetIdleTimer() // Start the timer

    return () => {
      if (idleTimer) clearTimeout(idleTimer)
      idleResetRef.current = null
      events.forEach(e => window.removeEventListener(e, resetIdleTimer))
    }
  }, [session, sessionId])

  const handleJiraTransition = async (status) => {
    if (!session?.jira_issue_key) return
    setJiraTransitioning(true)
    try {
      const { jiraApi } = await import('../api/jira')
      const res = await jiraApi.transitionIssue(session.jira_issue_key, status)
      setJiraTicket(res.data)
      setJiraComments(res.data?.comments || [])
      setJiraActivity(res.data?.activity || [])
      toast.success(`Ticket moved to ${status}`)
      if (res.data?.is_closed && validationResult?.passed) {
        toast.success('Scenario marked complete — Jira ticket closed!', { duration: 6000 })
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to update ticket')
    } finally {
      setJiraTransitioning(false)
    }
  }

  const handleJiraComment = async (text) => {
    if (!session?.jira_issue_key) return
    try {
      const { jiraApi } = await import('../api/jira')
      const baseline = (jiraComments || []).length
      const res = await jiraApi.addComment(session.jira_issue_key, text)
      const data = res.data || res
      setJiraTicket(data)
      setJiraComments(data?.comments || data?.recent_comments || [])
      setJiraActivity(data?.activity || [])

      if (data?.team_reply?.scheduled) {
        toast.success(
          `Teams notified — reply expected in ~${data.team_reply.delay_seconds || 30}s`,
          { duration: 5000 },
        )
        const scenarioId = session?.scenario?.id
        startJiraReplyPoll(data.team_reply, {
          commentCount: baseline + 1,
          reload: async () => {
            if (!scenarioId) return baseline + 1
            const fresh = await jiraApi.getScenarioTicket(scenarioId, { details: 1 })
            const fd = fresh.data || fresh
            const next = fd?.recent_comments || fd?.comments || []
            setJiraComments(next)
            if (fd?.ticket) setJiraTicket(fd.ticket)
            setJiraActivity(fd?.activity || [])
            return next.length
          },
        })
      } else {
        toast.success('Comment posted')
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to post comment')
    }
  }

  // ── ITSM ticket handlers ──
  const handleItsmTransition = async (state, extra = {}) => {
    if (!itsmTicket?.id) return
    setItsmBusy(true)
    try {
      const res = await itsmApi.transition(itsmTicket.id, state, extra)
      setItsmTicket(res.data)
      if (state === 'resolved' || state === 'closed') {
        toast.success(`Ticket ${res.data?.number} ${res.data?.state_label?.toLowerCase()}`)
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Could not change ticket state')
    } finally {
      setItsmBusy(false)
    }
  }

  const handleItsmTransfer = async (team, reason) => {
    if (!itsmTicket?.id) return
    setItsmBusy(true)
    try {
      const res = await itsmApi.transfer(itsmTicket.id, team, reason)
      setItsmTicket(res.data)
      toast.success(`Transferred to ${res.data?.assignment_group_label}`)
    } catch (err) {
      toast.error(err.response?.data?.error || 'Transfer failed')
    } finally {
      setItsmBusy(false)
    }
  }

  const handleItsmRaiseSubTicket = async (payload) => {
    if (!itsmTicket?.id) return
    setItsmBusy(true)
    try {
      const res = await itsmApi.raiseSubTicket(itsmTicket.id, payload)
      // The response carries the refreshed parent (with the new sub-ticket + notes).
      if (res.data?.parent) setItsmTicket(res.data.parent)
      const dev = res.data?.sub_ticket?.action_result?.device
      if (dev) {
        toast.success(`Storage attached ${dev}. Run a SCSI rescan (or reboot) on the server to see it.`, { duration: 7000 })
      } else {
        toast.success(`Sub-ticket ${res.data?.sub_ticket?.number} raised to the team`)
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Could not raise sub-ticket')
    } finally {
      setItsmBusy(false)
    }
  }

  const handleValidate = async () => {
    if (isPracticeLab) {
      toast(PRACTICE_NOTE, { icon: '📝', duration: 5000, ...TOAST })
      return
    }
    setValidating(true)
    try {
      const result = await labApi.validateLab(sessionId)
      setValidationResult(result)
      setSidebarTab('result')
      setSidebarOpen(true)
      if (result.passed) {
        setFailedValidationCount(0)
        toast.success(result.message || `Challenge solved! Score: ${result.score}`, { duration: 6000 })
        stopTimer()
        broadcastLabStopped(sessionId, 'completed', { closingDelayMs: LAB_CLOSE_SECONDS * 1000 })
        if (labChannelRef.current) {
          labChannelRef.current.postMessage({
            type: 'lab_stopped',
            sessionId,
            reason: 'completed',
            closingDelayMs: LAB_CLOSE_SECONDS * 1000,
          })
        }
        const slug = session?.scenario?.slug || session?.scenario_detail?.slug || ''
        scheduleLabClose(result, slug)
        if (session?.scenario?.id) {
          import('../api/jira').then(({ jiraApi }) =>
            jiraApi.getScenarioTicket(session.scenario.id, { details: 1 })
              .then(res => {
                setJiraComments(res.data?.recent_comments || [])
                setJiraActivity(res.data?.activity || [])
                if (res.data?.ticket) setJiraTicket(res.data.ticket)
              })
              .catch(() => {})
          )
        }
      } else {
        const nextFailures = failedValidationCount + 1
        setFailedValidationCount(nextFailures)
        toast('Validation failed. Keep trying!', { icon: '🔍', ...TOAST })
        if (
          nextFailures >= 3 &&
          !interviewMode &&
          !hints.interview_mode &&
          (hints.hints_used || 0) === 0 &&
          hints.next_available
        ) {
          setSidebarTab('hints')
          setSidebarOpen(true)
          toast('Looks like you are stuck — opening Hint 1: where to start looking.', {
            icon: '💡',
            duration: 5000,
            ...TOAST,
          })
          handleRevealHint()
        }
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'Validation error')
    } finally { setValidating(false) }
  }

  const handleGuidedStepVerify = async (idx, total) => {
    if (idx >= total - 1) {
      handleValidate()
      return
    }
    setValidating(true)
    try {
      const result = await labApi.validateGuidedStep(sessionId, idx)
      if (result.passed) {
        setGuidedDone(prev => ({ ...prev, [idx]: true }))
        setGuidedStep(s => Math.min(total - 1, s + 1))
        toast.success(result.message || 'Step verified — moving to the next step', { duration: 1800 })
      } else {
        // The backend now names the failing step and what it is still looking
        // for (audit L2335). `output` is what the check actually saw and was
        // being dropped on the floor here — show it under the explanation, but
        // visually separate and clipped so a chatty validator cannot bury the
        // guidance it is supposed to support.
        const detail = String(result.output || '').trim()
        const why = result.message || result.error
          || 'Step not verified yet — complete the command in the terminal'
        toast.error(
          detail ? `${why}\n\n${detail.slice(0, 300)}` : why,
          { duration: detail ? 6000 : 3500, style: { whiteSpace: 'pre-wrap' } },
        )
      }
    } catch (err) {
      toast.error(err.response?.data?.message || err.response?.data?.error || 'Step verification failed')
    } finally {
      setValidating(false)
    }
  }

  async function handleRevealHint() {
    try {
      const result = interviewMode || hints.interview_mode
        ? await labApi.revealAiHint(sessionId)
        : await labApi.revealHint(sessionId)
      setHints(prev => ({
        ...prev,
        revealed: result.tiers ? result.tiers.filter((t) => t.revealed) : [...prev.revealed, result.hint],
        tiers: result.tiers ?? prev.tiers,
        hints_used: result.hints_used,
        next_available: result.next_available ?? (result.hints_used < (result.total_hints ?? prev.total_hints)),
        total_hints: result.total_hints ?? prev.total_hints,
      }))
    } catch (err) {
      const code = err.response?.data?.code
      if (code === 'INTERVIEW_MODE') {
        setInterviewMode(true)
        toast('Use AI coaching hints in interview mode', { icon: '🎯', ...TOAST })
      } else {
        toast.error(err.response?.data?.error || 'No more hints')
      }
    }
  }

  const toggleHintCollapsed = (order) => {
    setCollapsedHints(prev => ({ ...prev, [order]: !prev[order] }))
  }


  const handlePauseLab = async () => {
    if (pausing) return
    setPausing(true)
    try {
      await labApi.pauseLab(sessionId)
      toast.success('Lab paused. Resume it from Lab History or the lab\'s page.', TOAST)
      stopTimer()
      navigate('/history')
    } catch (err) {
      toast.error(err?.response?.data?.error || 'The lab could not be paused.', TOAST)
    } finally {
      setPausing(false)
    }
  }

  const pauseButton = untimed && (
    <button
      type="button"
      onClick={handlePauseLab}
      disabled={pausing}
      title="Set this lab aside and come back to it later"
      className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-700 text-surface-300 hover:text-white text-xs disabled:opacity-50"
    >
      <Pause size={13} /> {pausing ? 'Pausing…' : 'Pause'}
    </button>
  )

  const handleExtendLab = async () => {
    if (extending) return
    setExtending(true)
    try {
      const res = await labApi.extendLab(sessionId)
      setExtensionsUsed(res.extensions_used)
      startTimer(res.time_remaining, async () => {
        await labApi.stopLab(sessionId)
        clearSession()
        navigate(getLabExitPath(session, '', techSlugRef, scenarioSlugRef))
      })
      toast.success(`+30 min added. ${res.extensions_remaining} extension${res.extensions_remaining !== 1 ? 's' : ''} remaining today.`)
    } catch (err) {
      toast.error(err.response?.data?.error || 'Extension unavailable')
    } finally {
      setExtending(false)
    }
  }

  const handleAiHint = async () => {
    setAiHintLoading(true)
    try {
      const res = await api.post(`/labs/${sessionId}/ai-hint/`)
      // The endpoint returns a hint OBJECT ({content, ai_generated, order, penalty})
      // for the no-question path and a string `answer` for typed questions —
      // normalize to a string so React never tries to render the raw object.
      const h = res.data.hint
      setAiHint(typeof h === 'string' ? h : (h?.content ?? h?.answer ?? res.data.answer ?? ''))
      if (res.data.credits_remaining != null) {
        setAiCreditsRemaining(res.data.credits_remaining)
      }
    } catch (err) {
      toast.error(err.response?.data?.error || 'AI hint unavailable')
    } finally {
      setAiHintLoading(false)
    }
  }

  const handleToggleBookmark = async () => {
    const scenarioId = session?.scenario?.id || session?.scenario_detail?.id
    if (!scenarioId || bookmarking) return
    setBookmarking(true)
    // Optimistic: the pip is a one-bit control and a round-trip lag on it feels
    // broken. Reconciled from the response, reverted on failure.
    const next = !bookmarked
    setBookmarked(next)
    try {
      const res = await scenarioApi.toggleBookmark(scenarioId)
      setBookmarked(res.bookmarked)
      toast.success(res.bookmarked ? 'Saved to bookmarks' : 'Removed from bookmarks', { duration: 1800 })
    } catch {
      setBookmarked(!next)
      toast.error('Could not update bookmark')
    } finally {
      setBookmarking(false)
    }
  }

  const handleRatingSubmit = async (starValue) => {
    if (ratingSubmitting || hasRated) return
    setRating(starValue)
    setRatingSubmitting(true)
    try {
      const scenarioId = session?.scenario?.id || session?.scenario_detail?.id
      await ratingsApi.submitRating({ ratingType: 'scenario', scenario: scenarioId, score: starValue, review: '' })
      setHasRated(true)
    } catch (err) {
      toast.error(err.response?.data?.error || 'Failed to submit rating')
    } finally {
      setRatingSubmitting(false)
    }
  }

  const handleStop = async () => {
    stoppingRef.current = true
    setStopping(true)
    try {
      if (isTerraformLab(scenario) || /aws/.test(`${scenario?.slug || ''} ${scenario?.technology?.slug || ''}`.toLowerCase())) {
        resetTerraformAwsLabState()
      }
      // Keep the lab UI mounted until teardown finishes — clearing session early
      // races the status poll and bounced users to the scenario page mid-stop.
      const result = await labApi.stopLab(sessionId)

      // Close sibling tabs early, but do NOT broadcast lab_stopped to this tab's
      // channel until teardown completes (BroadcastChannel includes the sender).
      closeLabChildTabs(sessionId)

      // For cloud labs, wait until the EC2/DO instance is fully terminated
      if (result?.is_cloud && !IS_DESKTOP) {
        toast('Terminating cloud server — please wait...', { icon: '☁️', duration: 8000, ...TOAST })
        const maxWait = 90 // seconds — DO/EC2 destroy can exceed 30s
        const start = Date.now()
        while ((Date.now() - start) / 1000 < maxWait) {
          await new Promise(r => setTimeout(r, 2500))
          try {
            const labs = await labApi.getActiveLabs()
            const lab = labs.find(l => l.id === sessionId)
            if (!lab || lab.status === 'TERMINATED' || lab.status === 'EXPIRED') break
            if (lab.status === 'STOPPING' || lab.status === 'TERMINATING') continue
          } catch {
            break
          }
        }
      }

      const stopDest = getLabExitPath(session, '', techSlugRef, scenarioSlugRef)
      clearSession()
      stopTimer()
      broadcastLabStopped(sessionId, 'stopped')
      if (labChannelRef.current) {
        labChannelRef.current.postMessage({ type: 'lab_stopped', sessionId, reason: 'stopped' })
      }
      toast.success('Lab stopped successfully')
      navigate(stopDest)
    } catch {
      toast.error('Failed to stop lab — still on this page so you can retry')
    } finally {
      stoppingRef.current = false
      setStopping(false)
      setShowStopConfirm(false)
    }
  }

  const scenario = session?.scenario_detail || session?.scenario || {}
  const isPracticeLab = Boolean(session?.scenario?.is_practice || session?.scenario_detail?.is_practice)
  // Keep the technology slug in a ref so async/cross-tab handlers (which don't
  // re-subscribe on session changes) can route back to the technology page.
  techSlugRef.current = scenario?.technology?.slug || techSlugRef.current
  scenarioSlugRef.current = scenario?.slug || scenarioSlugRef.current
  const labHosts = session?.lab_hosts || []

  const blockedCmds = useMemo(
    () => (Array.isArray(scenario.blocked_commands) ? scenario.blocked_commands : []),
    [scenario.blocked_commands],
  )
  const terminalSession = useMemo(() => {
    if (!session || session.status !== 'RUNNING') return null
    return {
      status: session.status,
      provider: session.provider,
      container_id: session.container_id,
      instance_id: session.instance_id,
      simulation_type: scenario?.simulation_type,
      technology_slug: scenario?.technology?.slug,
      technology_name: scenario?.technology?.name,
      scenario_slug: scenario?.slug,
    }
  }, [
    session?.status,
    session?.provider,
    session?.container_id,
    session?.instance_id,
    scenario?.simulation_type,
    scenario?.technology?.slug,
    scenario?.technology?.name,
    scenario?.slug,
  ])

  // Shared readiness/retry helper for every terminal send in this page. Instead
  // of firing once and toasting on failure, we (1) make sure the target host is
  // the active terminal (a host switch remounts the pane, so we must wait for
  // the fresh xterm dynamic-import + WebSocket handshake), (2) poll isConnected()
  // on a bounded loop, (3) queue the command so it auto-flushes on the onReady
  // callback if the socket becomes ready first, and (4) toast a single error
  // only after the timeout expires.
  const sendToHostTerminal = useCallback((cmd, host, { timeoutMs = 6000, intervalMs = 200 } = {}) => {
    const targetHost = host || terminalHost
    const switching = targetHost !== terminalHost
    if (switching) setTerminalHost(targetHost)

    // Queue so onReady can flush it the moment the socket connects, even if that
    // happens between poll ticks or before this host's terminal has mounted.
    // Cancel any in-flight loop for this host first (last write wins).
    sendCancelRef.current[targetHost]?.()
    pendingSendRef.current[targetHost] = cmd

    const cancel = scheduleReadySend(cmd, {
      // Skip if handleTerminalReady already flushed this queued command.
      getTerminal: () => (pendingSendRef.current[targetHost] === cmd ? terminalRefs.current[targetHost] : null),
      onSuccess: () => {
        delete pendingSendRef.current[targetHost]
        delete sendCancelRef.current[targetHost]
        toast.success(`Sent: ${cmd.split('\n')[0].slice(0, 42)}`, { duration: 2000 })
      },
      onError: () => {
        delete pendingSendRef.current[targetHost]
        delete sendCancelRef.current[targetHost]
        toast.error('Terminal not ready — wait for connection')
      },
      timeoutMs,
      intervalMs,
      // A host switch remounts the pane (cold xterm import + WS handshake), so
      // give it a tick before the first poll; a same-host send polls immediately.
      initialDelayMs: switching ? intervalMs : 0,
    })
    sendCancelRef.current[targetHost] = cancel
  }, [terminalHost])

  const sendSimCommand = useCallback((cmd, host) => {
    sendToHostTerminal(cmd, host)
  }, [sendToHostTerminal])

  // ImageDev / Packer labs: auto-open Packer IDE (must run before any early return).
  // Skip when VyOS is the primary companion intent — PXE underlay labs must not
  // land on Packer/MAAS by mistake.
  useEffect(() => {
    if (!sessionId || loading || provisioning || !scenario) return undefined
    const tech = (scenario?.technology?.slug || '').toLowerCase()
    const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()
    const vyos = consolesInclude(scenario?.consoles, 'vyos')
      || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)
    if (vyos) return undefined
    const packer = consolesInclude(scenario?.consoles, 'packer')
      || (tech === 'ai-infra' && /packer|image[-_]?factory|imagedev|libguestfs|cloud-init|e2e-image|gpu-image/.test(hay))
      || /packer|image[-_]?factory|imagedev/.test(hay)
    if (packer) {
      setShowBaremetalSim(false)
      setShowAwxSim(false)
      setShowVyosSim(false)
      setShowPackerSim(true)
    }
    return undefined
  }, [sessionId, loading, provisioning, scenario])

  // VyOS underlay labs: auto-open VyOS and close MAAS/AWX/Packer so the router
  // console is what the learner sees — not Bare Metal.
  useEffect(() => {
    if (!sessionId || loading || provisioning || !scenario) return undefined
    const tech = (scenario?.technology?.slug || '').toLowerCase()
    const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()
    const vyos = consolesInclude(scenario?.consoles, 'vyos')
      || (tech === 'ai-infra' && /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay))
      || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)
    if (vyos) {
      setShowBaremetalSim(false)
      setShowPackerSim(false)
      setShowAwxSim(false)
      setShowDatacenterSim(false)
      setShowVyosSim(true)
    }
    return undefined
  }, [sessionId, loading, provisioning, scenario])

  // AWX companion labs (incl. AI Infra fleet): auto-open AWX when listed in
  // consoles, unless Packer/VyOS already owns the first screen.
  useEffect(() => {
    if (!sessionId || loading || provisioning || !scenario) return undefined
    if (crossTechConsoles(scenario).length) return undefined // CrossTechConsoles offers them
    const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()
    const vyos = consolesInclude(scenario?.consoles, 'vyos') || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)
    const packer = consolesInclude(scenario?.consoles, 'packer')
      || /packer|image[-_]?factory|imagedev/.test(hay)
    if (vyos || packer) return undefined
    const awx = consolesInclude(scenario?.consoles, 'awx')
      || consolesInclude(scenario?.consoles, 'ansible')
      || /(?:^|[-_/])awx(?:[-_/]|$)/.test(hay)
    // A primary AWX lab already shows the console inline (PrimaryLabSim): opening the companion overlay as well stacked a second,
    // signed-out copy of the console under it.
    if (awx && !awxIsPrimaryRef.current) {
      setShowBaremetalSim(false)
      setShowPackerSim(false)
      setShowVyosSim(false)
      setShowAwxSim(true)
    }
    return undefined
  }, [sessionId, loading, provisioning, scenario])

  if (loading || provisioning) {
    const cloudSteps = [
      { label: 'Launching cloud server', done: provisioningStep >= 1 },
      { label: 'Booting operating system', done: provisioningStep >= 2 },
      { label: 'Installing packages & tools', done: provisioningStep >= 3 },
      { label: 'Setting up broken scenario', done: provisioningStep >= 4 },
      { label: 'Starting terminal session', done: provisioningStep >= 5 },
    ]
    const dockerSteps = [
      { label: IS_DESKTOP ? 'Server is provisioning' : 'Creating isolated container', done: provisioningStep >= 1 },
      { label: 'Setting up broken scenario', done: provisioningStep >= 2 },
      { label: 'Starting terminal session', done: provisioningStep >= 3 },
    ]
    const steps = isCloudLab ? cloudSteps : dockerSteps

    return (
    <div className="flex items-center justify-center h-screen bg-surface-950">
      <div
        className="text-center max-w-sm"
        aria-live="polite"
        aria-atomic="true"
        role="status"
      >
        <div className="relative mb-6">
          <div className="w-20 h-20 border-4 border-accent-cyan/20 border-t-accent-cyan rounded-full animate-spin mx-auto" />
          <div className="absolute inset-0 flex items-center justify-center">
            <div className="w-10 h-10 rounded-lg bg-gradient-to-br from-accent-cyan to-brand-600 flex items-center justify-center">
              <span className="text-white font-bold text-lg">F</span>
            </div>
          </div>
        </div>
        <h2 className="text-xl font-bold text-white mb-2">
          {provisioning
            ? (isCloudLab ? 'Launching Cloud Server' : IS_DESKTOP ? 'Server is provisioning' : 'Preparing Lab Environment')
            : 'Connecting to Lab...'}
        </h2>
        {provisioning && isCloudLab && (
          <p className="text-sm text-accent-cyan mb-4">
            Please wait — cloud servers take 60–90 seconds to boot
          </p>
        )}
        <div className="space-y-3 mt-6">
          {steps.map((step, i) => {
            const isActive = !step.done && (i === 0 || steps[i - 1]?.done)
            return (
            <div key={i} className={`flex items-center gap-3 px-4 py-2 rounded-lg transition-all ${
              step.done ? 'bg-accent-green/10 border border-accent-green/20' : isActive ? 'bg-surface-800/80 border border-accent-cyan/30' : 'bg-surface-800/50 border border-surface-700/50'
            }`}>
              {step.done ? (
                <CheckCircle2 size={16} className="text-accent-green shrink-0" />
              ) : isActive ? (
                <div className="w-4 h-4 border-2 border-accent-cyan border-t-transparent rounded-full animate-spin shrink-0" />
              ) : (
                <div className="w-4 h-4 rounded-full border border-surface-600 shrink-0" />
              )}
              <span className={`text-sm ${step.done ? 'text-accent-green' : isActive ? 'text-white' : 'text-surface-500'}`}>
                {step.label}
              </span>
            </div>
          )})}
        </div>
        {provisioning && (
          <p className="text-xs text-surface-500 mt-6">
            {provisioningStuck
              ? 'Provisioning is taking longer than expected. You can wait, go back, or retry.'
              : isCloudLab
              ? `Elapsed: ${provisioningElapsed}s — this usually takes 60–90 seconds`
              : 'This usually takes 5–15 seconds...'}
          </p>
        )}
        {provisioningStuck && (
          <div className="flex flex-wrap gap-3 justify-center mt-4">
            <button type="button" onClick={() => navigate(getLabExitPath(session, '', techSlugRef, scenarioSlugRef))} className="btn-secondary text-sm px-4">
              Back to labs
            </button>
            <button
              type="button"
              onClick={() => { setProvisioningStuck(false); setProvisioningElapsed(0); window.location.reload() }}
              className="btn-primary text-sm px-4"
            >
              Retry
            </button>
          </div>
        )}
      </div>
    </div>
  )}

  const useDualPane = Boolean(scenario.dual_terminal && labHosts.filter(h => h.name !== 'ssh_client').length >= 2)
  const dualHosts = useDualPane
    ? labHosts.filter(h => h.name !== 'ssh_client').slice(0, 2)
    : []
  const isSimulationLab = session?.provider === 'simulation' || scenario.lab_mode === 'simulation'
  // Cross-technology labs (shared server in both VMware + terminal) open the Linux
  // terminal but expose an "Open VMware" link so the hypervisor-side step can be
  // performed in the SAME lab session.
  const ticketConsoles = crossTechConsoles(scenario)
  // Such a lab has its own console list, so none of the single-console or companion heuristics below apply to it.
  const hasTicketConsoles = ticketConsoles.length > 0
  // A terminal-only lab takes none of the console heuristics either, whatever its technology or slug says.
  const isCrossTech = Boolean(scenario?.cross_technology) || hasTicketConsoles || isTerminalOnlyLab(scenario)
  // Prefer YAML/API consoles when present; empty → keep slug heuristics below.
  const consolesKind = !isCrossTech ? resolvePrimarySimFromConsoles(scenario?.consoles) : null
  const isVmwareLab = !isCrossTech && (
    consolesKind === 'vmware'
    || (!consolesKind && (
      scenario?.technology?.slug === 'vmware'
      || scenario?.simulation_type === 'vmware'
    ))
  )
  // Monitoring labs (Grafana + Prometheus) open the in-app observability
  // simulator inline (login gate → dashboards/panels/alerts + PromQL), the same
  // way prompt/coding labs open their own surface. No dedicated route needed.
  const monitoringSimType = ['grafana', 'prometheus', 'monitoring', 'opentelemetry'].includes(scenario?.simulation_type)
  const monitoringTech = ['grafana', 'prometheus', 'opentelemetry'].includes(scenario?.technology?.slug)
  // The lab-session payload carries the LIST serializer of the scenario (no `consoles`), so the slug prefix of the dedicated
  // otel-* / mesh-* console labs must also keep them away from the Monitoring and Kubernetes heuristics below.
  const ownConsoleSlug = hasDedicatedConsoleSlug(scenario)
  const isMonitoringLab = !isCrossTech && !ownConsoleSlug && (
    consolesKind === 'monitoring'
    || (!consolesKind && (monitoringSimType || monitoringTech))
  )
  const monitoringFlavor = (scenario?.simulation_type === 'prometheus' || scenario?.technology?.slug === 'prometheus')
    ? 'prometheus' : 'grafana'
  // Nmap + Wireshark labs open their own in-app simulator inline (target/flags
  // scan builder, packet capture/display filters + follow-stream) — mirroring the
  // Monitoring sim. Keyed on simulation_type or technology slug. No new route.
  const isNmapLab = !isCrossTech && (
    consolesKind === 'nmap'
    || (!consolesKind && (
      scenario?.simulation_type === 'nmap' || scenario?.technology?.slug === 'nmap'
    ))
  )
  const isWiresharkLab = !isCrossTech && (
    consolesKind === 'wireshark'
    || (!consolesKind && (
      scenario?.simulation_type === 'wireshark' || scenario?.technology?.slug === 'wireshark'
    ))
  )
  // OpenTelemetry Collector and service-mesh configuration labs: their own console (config editor + backend/traffic viewers +
  // task checklist). Keyed on the scenario's `consoles` (otel / mesh) or the lab slug prefix; this must win over the Monitoring
  // console (which opentelemetry used to open) and the Kubernetes console (which service-mesh used to open).
  const isOtelLab = !isCrossTech && (consolesKind === 'otel' || (!consolesKind && (scenario?.slug || '').startsWith('otel-')))
  const isMeshLab = !isCrossTech && (consolesKind === 'mesh' || (!consolesKind && (scenario?.slug || '').startsWith('mesh-')))
  // Data Science DASHBOARD labs open the in-app dashboard builder inline (dataset
  // preview + dimension/measure/aggregation/filter/chart pickers + a rendered
  // chart). Keyed ONLY on simulation_type 'data-dashboard' — NOT the technology
  // slug, because data-science also hosts coding_mode labs that must keep opening
  // the code IDE.
  // NB: seed_scenarios historically normalized unknown simulation_type -> 'generic';
  // slug prefix remains a fallback until specialty types are reseeded.
  const isDataDashboardLab = !isCrossTech && (
    consolesKind === 'datadashboard'
    || (!consolesKind && (
      scenario?.simulation_type === 'data-dashboard' || (scenario?.slug || '').startsWith('ds-dashboard-')
    ))
  )
  // AI Agent / Workflow labs open the in-app n8n-style node-graph builder inline
  // (palette → canvas → config panel → Run → execution trace + final output).
  // Keyed ONLY on simulation_type 'ai-agent' — NOT the technology slug, because
  // the ai-ml technology also hosts coding_mode labs that must keep opening the
  // code IDE. Mirrors the data-dashboard detection above.
  const isAgentLab = !isCrossTech && (
    consolesKind === 'agent'
    || (!consolesKind && (
      scenario?.simulation_type === 'ai-agent' || (scenario?.slug || '').startsWith('agent-')
    ))
  )
  // Windows Server GUI labs open the in-app Server Manager / Active Directory /
  // Windows Update / Services simulator inline. Match simulation_type, technology
  // slug, and win-* scenario slugs so every Windows lab opens the GUI mock.
  const isWindowsGuiLab = !isCrossTech && (
    consolesKind === 'windows'
    || (!consolesKind && (
      scenario?.simulation_type === 'windows-server'
      || scenario?.simulation_type === 'windows'
      || scenario?.technology?.slug === 'windows'
      || (scenario?.slug || '').startsWith('win-gui-')
      || (scenario?.slug || '').startsWith('win-')
    ))
  )
  // PeopleSoft labs open the PIA simulator inline. peoplesoft is a dedicated
  // technology with no coding labs, so the slug prefix, sim type, or tech slug
  // all reliably identify it (sim type normalizes to 'generic' in the DB).
  const isPeopleSoftLab = !isCrossTech && (
    consolesKind === 'peoplesoft'
    || (!consolesKind && (
      scenario?.simulation_type === 'peoplesoft'
      || scenario?.technology?.slug === 'peoplesoft'
      || (scenario?.slug || '').startsWith('ps-')
    ))
  )
  // AWX/Tower detection — match the sim type, slug, title, or tags so EVERY
  // AWX-themed lab opens the AWX simulator as primary — but NOT for ai-infra
  // (those keep terminal/MAAS/Packer primary and open AWX as a companion overlay).
  const techSlugLcEarly = (scenario?.technology?.slug || '').toLowerCase()
  const _awxHay = scenarioTagHaystack(scenario)
  const isAwxLab = !isCrossTech && techSlugLcEarly !== 'ai-infra' && (
    consolesKind === 'awx'
    || (!consolesKind && (
      scenario?.simulation_type === 'ansible-awx'
      || techSlugLcEarly === 'ansible-awx'
      || (scenario?.slug || '').startsWith('awx-')
      || (scenario?.slug || '').startsWith('academy-awx-')
      || ((techSlugLcEarly === 'ansible' || techSlugLcEarly === '') && (
        /\bawx\b/.test(_awxHay)
        || /\btower\b/.test(_awxHay)
        || _awxHay.includes('automation controller')
      ))
    ))
  )
  const isTerraformSimLab = !isCrossTech && (
    consolesKind === 'terraform' || (!consolesKind && isTerraformLab(scenario))
  )
  // AWS console heroes (aws-/ec2-/…) use the AWS Console as primary UI.
  // Academy packs (academy-aws-*) grade via the Lab Server terminal FIXED-OK
  // path — keep the terminal primary so learners are not stuck in a console
  // that never satisfies Check Solution.
  const isAwsAcademyLab = (scenario?.slug || '').startsWith('academy-aws-')
  const isAwsLab = !isCrossTech && !isTerraformSimLab && !isAwsAcademyLab && (
    consolesKind === 'aws'
    || (!consolesKind && (
      scenario?.simulation_type === 'aws'
      || scenario?.technology?.slug === 'aws'
      || (scenario?.slug || '').startsWith('aws-')
      || (scenario?.slug || '').startsWith('ec2-')
      || (scenario?.slug || '').startsWith('s3-')
      || (scenario?.slug || '').startsWith('iam-')
    ))
  )
  const techSlugLc = (scenario?.technology?.slug || '').toLowerCase()
  // Packer image-factory labs keep the terminal primary (CVE/MAAS grading) and
  // open a companion HCL workspace IDE — not coding_mode / CodingIDE.
  // Allow cross_technology academy packs (academy-ai-infra-*-integration-packer*).
  const _packerHay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''} ${(scenario?.description || '').slice(0, 400)}`.toLowerCase()
  // AI Infra Image Factory is first-class: Packer IDE for packer/imagedev/cloud-init
  // /gpu-image labs, plus any scenario that lists the packer console.
  const isPackerLab = !isTerraformSimLab && (
    consolesInclude(scenario?.consoles, 'packer')
    || (techSlugLc === 'ai-infra' && /packer|image[-_]?factory|imagedev|libguestfs|cloud-init|e2e-image|gpu-image|boot-resource|custom\/h\d{2,3}/.test(_packerHay))
    || /packer|image[-_]?factory|imagedev/.test(_packerHay)
  )
  // VyOS labs grade via the router CLI in Lab Terminal — do NOT make MAAS the
  // primary GUI (simulation_type is often baremetal for PXE underlay). MAAS/LXD/
  // AWX/DC stay companion overlays with full lab chrome.
  const isVyosLab = (
    consolesInclude(scenario?.consoles, 'vyos')
    || /(?:^|[-_/])vyos(?:[-_/]|$)/i.test(scenario?.slug || '')
    || /\bvyos\b/i.test(`${scenario?.title || ''} ${scenario?.topic || ''}`)
  )
  const isBaremetalGuiLab = !isCrossTech && !isVyosLab && !isPackerLab && (
    consolesKind === 'baremetal'
    || (!consolesKind && (
      scenario?.simulation_type === 'baremetal'
      || techSlugLc === 'baremetal'
      || (scenario?.slug || '').startsWith('academy-baremetal-')
      || (scenario?.slug || '').startsWith('baremetal-')
      || /maas|lxd|lxc|kvm|virsh|ipmi|pxe/.test((scenario?.slug || '').toLowerCase())
    ))
  )
  // Enterprise storage / DC / SOC simulators — each is a dedicated technology
  // (see scenarios/<tech>/technology.yaml) with a matching backend engine under
  // apps/vmware_sim/. Gate on simulation_type OR technology slug OR slug prefix,
  // mirroring every other dedicated-tech sim detection above.
  const isCommvaultLab = !isCrossTech && (
    consolesKind === 'commvault'
    || (!consolesKind && (
      scenario?.simulation_type === 'commvault'
      || scenario?.technology?.slug === 'commvault'
      || (scenario?.slug || '').startsWith('cv-')
      || (scenario?.slug || '').startsWith('commvault-')
      || (scenario?.slug || '').startsWith('academy-commvault-')
    ))
  )
  const isNetappLab = !isCrossTech && (
    consolesKind === 'netapp'
    || (!consolesKind && (
      scenario?.simulation_type === 'netapp'
      || scenario?.technology?.slug === 'netapp'
      || (scenario?.slug || '').startsWith('netapp-')
      || (scenario?.slug || '').startsWith('ontap-')
      || (scenario?.slug || '').startsWith('academy-netapp-')
    ))
  )
  const isDellemcLab = !isCrossTech && (
    consolesKind === 'dellemc'
    || (!consolesKind && (
      scenario?.simulation_type === 'dellemc'
      || scenario?.technology?.slug === 'dellemc'
      || (scenario?.slug || '').startsWith('dellemc-')
      || (scenario?.slug || '').startsWith('powermax-')
      || (scenario?.slug || '').startsWith('academy-dellemc-')
    ))
  )
  const isDatacenterLab = !isCrossTech && (
    consolesKind === 'datacenter'
    || (!consolesKind && (
      scenario?.simulation_type === 'datacenter'
      || scenario?.technology?.slug === 'datacenter'
      || (scenario?.slug || '').startsWith('datacenter-')
      || (scenario?.slug || '').startsWith('dc-')
      || (scenario?.slug || '').startsWith('academy-datacenter-')
    ))
  )
  const isSocLab = !isCrossTech && (
    consolesKind === 'soc'
    || (!consolesKind && (
      scenario?.simulation_type === 'soc'
      || scenario?.technology?.slug === 'soc'
      || (scenario?.slug || '').startsWith('soc-')
      || (scenario?.slug || '').startsWith('academy-soc-')
    ))
  )
  const isAzureLab = !isCrossTech && (
    consolesKind === 'azure'
    || (!consolesKind && (
      scenario?.simulation_type === 'azure'
      || scenario?.technology?.slug === 'azure'
      || (scenario?.slug || '').startsWith('azure-')
      || (scenario?.slug || '').startsWith('academy-azure-')
    ))
  )
  const isGcpLab = !isCrossTech && (
    consolesKind === 'gcp'
    || (!consolesKind && (
      scenario?.simulation_type === 'gcp'
      || scenario?.technology?.slug === 'gcp'
      || (scenario?.slug || '').startsWith('gcp-')
      || (scenario?.slug || '').startsWith('academy-gcp-')
    ))
  )
  const isOpenStackLab = !isCrossTech && (
    consolesKind === 'openstack'
    || (!consolesKind && (
      scenario?.simulation_type === 'openstack'
      || scenario?.technology?.slug === 'openstack'
      || (scenario?.slug || '').startsWith('openstack-')
      || (scenario?.slug || '').startsWith('academy-openstack-')
    ))
  )
  const isK8sVmwareLab = isKubernetesVmwareScenario(scenario)
  const isK8sLab = isK8sVmwareLab || (!isCrossTech && !ownConsoleSlug && (
    consolesKind === 'k8s'
    || (!consolesKind && (
      scenario?.simulation_type === 'kubernetes'
      || scenario?.simulation_type === 'k8s'
      || scenario?.technology?.slug === 'kubernetes'
      || scenario?.technology?.slug === 'k8s'
      || scenario?.technology?.slug === 'openshift'
      || scenario?.technology?.slug === 'service-mesh'
      || (scenario?.slug || '').startsWith('kubernetes-')
      || (scenario?.slug || '').startsWith('k8s-')
      || (scenario?.slug || '').startsWith('openshift-')
      || (scenario?.slug || '').startsWith('academy-kubernetes-')
      || (scenario?.slug || '').startsWith('academy-k8s-')
      || (scenario?.slug || '').startsWith('academy-openshift-')
      || (scenario?.slug || '').startsWith('service-mesh-')
      || (scenario?.slug || '').startsWith('academy-service-mesh-')
      || (scenario?.slug || '').startsWith('istio-')
      || (scenario?.slug || '').startsWith('linkerd-')
    ))
  ))
  // CI/CD / GitOps / GitHub Actions — after k8s so kubernetes-* slugs under devops
  // folder do not open the wrong console.
  const isDevOpsPipelineLab = !isCrossTech && !isK8sLab && (
    consolesKind === 'cicd'
    // Grafana/Prometheus labs whose slug merely contains a CI word (graf-alert-pipeline) belong to the Monitoring console.
    || (!consolesKind && !monitoringTech && (
      ['devops', 'gitops', 'github', 'cicd', 'devsecops-supplychain'].includes(techSlugLc)
      || scenario?.simulation_type === 'devops'
      || /jenkins|gitlab|pipeline|argocd|flux|helm|sonar|ci-pipeline|cicd|gitops|github|gh-actions|academy-gitops|academy-devops|devsecops|supplychain|cosign|sbom/.test(
        (scenario?.slug || '').toLowerCase(),
      )
    ))
  )
  const isDockerLab = !isCrossTech && !isK8sLab && (
    consolesKind === 'docker'
    || (!consolesKind && (
      scenario?.simulation_type === 'docker'
      || scenario?.technology?.slug === 'docker'
      || (scenario?.slug || '').startsWith('docker-')
      || (scenario?.slug || '').startsWith('academy-docker-')
    ))
  )
  // GPU node / AI-infrastructure labs (gn-*, inf-*): graded on a modelled GPU node. Selected by YAML `consoles: [gpu]` or the lab slug
  // prefix; the legacy gpu-* and academy-gpu-* terminal labs keep the terminal.
  const isGpuLab = !isCrossTech && (
    consolesKind === 'gpu'
    || (!consolesKind && /^(gn|inf)-/.test(scenario?.slug || ''))
  )
  const isNetlabLab = !isCrossTech && (
    consolesKind === 'netlab'
    || (!consolesKind && (scenario?.slug || '').startsWith('net-') && scenario?.technology?.slug === 'networking')
  )
  // Security workbench (security + devsecops-supplychain remediation labs): code / config / pipeline editing graded by hidden attack and
  // legitimate-use cases. Selected by YAML `consoles: [secops]` or simulation_type; never by slug (legacy security labs stay terminal labs).
  const isSecopsLab = !isCrossTech && (
    consolesKind === 'secops'
    || (!consolesKind && scenario?.simulation_type === 'secops')
  )
  awxIsPrimaryRef.current = isAwxLab
  const isSimPrimaryLab = (!isCrossTech || isK8sVmwareLab) && (
    isSecopsLab || isAwsLab || isDevOpsPipelineLab || isTerraformSimLab || isAwxLab || isMonitoringLab || isWindowsGuiLab
    || isPeopleSoftLab || isBaremetalGuiLab || isDataDashboardLab || isAgentLab
    || isNmapLab || isWiresharkLab || isOtelLab || isMeshLab
    || isCommvaultLab || isNetappLab || isDellemcLab || isDatacenterLab || isSocLab || isAzureLab || isGcpLab
    || isOpenStackLab || isK8sLab || isDockerLab || isNetlabLab || isGpuLab
  )
  const simOverlayOpen = Boolean(crossConsole) || (!isSimPrimaryLab && (
    showMonitoringSim || showNmapSim || showWiresharkSim
    || showDataDashboardSim || showAgentSim || showWindowsSim || showPeopleSoftSim
    || showAwxSim || showBaremetalSim || showLxdSim || showTerraformSim || showAwsSim || showCicdSim
    || showDatacenterSim || showPackerSim || showAzureSim || showGcpSim || showVyosSim
  ))
  const primarySimKind = isSecopsLab ? 'secops'
    : isAwsLab ? 'aws'
    : isK8sLab ? 'k8s'
    : isDockerLab ? 'docker'
    : isGpuLab ? 'gpu'
    : isNetlabLab ? 'netlab'
    : isDevOpsPipelineLab ? 'cicd'
    : isTerraformSimLab ? 'terraform'
    : isAwxLab ? 'awx'
    : isMonitoringLab ? 'monitoring'
    : isWindowsGuiLab ? 'windows'
    : isPeopleSoftLab ? 'peoplesoft'
    : isBaremetalGuiLab ? 'baremetal'
    : isDataDashboardLab ? 'datadashboard'
    : isAgentLab ? 'agent'
    : isNmapLab ? 'nmap'
    : isWiresharkLab ? 'wireshark'
    : isOtelLab ? 'otel'
    : isMeshLab ? 'mesh'
    : isCommvaultLab ? 'commvault'
    : isNetappLab ? 'netapp'
    : isDellemcLab ? 'dellemc'
    : isDatacenterLab ? 'datacenter'
    : isSocLab ? 'soc'
    : isAzureLab ? 'azure'
    : isGcpLab ? 'gcp'
    : isOpenStackLab ? 'openstack'
    : null
  const solved = validationResult?.passed
  const simChromeProps = {
    onHints: () => { setSidebarTab('hints'); setSidebarOpen(true) },
    onCheck: handleValidate,
    onStop: () => setShowStopConfirm(true),
    onExtend: untimed ? undefined : handleExtendLab,
    hintsLabel: `Hints (${hints.hints_used}/${hints.total_hints})`,
    checkDisabled: validating || solved || isPracticeLab,
    extendDisabled: extending || extensionsUsed >= EXTENSION_CAP,
    // LabRunner is the only place that knows WHICH condition disabled these, so
    // it names it. LabChromeControls falls back to a generic string for the
    // simulators that still pass bare booleans (audit L2306).
    checkDisabledReason: isPracticeLab
      ? PRACTICE_NOTE
      : solved
      ? 'Already solved — this lab is complete.'
      : 'Checking your work…',
    extendDisabledReason: extensionsUsed >= EXTENSION_CAP
      ? 'No extensions left today (limit 2 per day).'
      : 'Adding 30 minutes…',
  }
  // Companion overlays must sit above the lab sidebar (z-70) and keep Close +
  // Hints/Check/+30m/Stop — never pass embedded=true (that hid chrome).
  // `absolute` inside the lab screen, offset by the lab panel so hints stay readable.
  const companionOverlayClass = 'absolute inset-y-0 right-0 left-0 sm:left-[var(--lab-panel-left,0px)] z-[80] bg-surface-950 flex flex-col min-h-0'
  const isCrossTechMonitoring = isCrossTech && !hasTicketConsoles && (
    ['grafana', 'prometheus'].includes(scenario?.technology?.slug)
    || /monitor|grafana|prometheus/.test((scenario?.slug || '').toLowerCase())
  )
  const isCrossTechMonitoringSplit = isCrossTechMonitoring
  const crossTechMonitoringFlavor = isCrossTechMonitoring && scenario?.technology?.slug === 'prometheus'
    ? 'prometheus' : 'grafana'
  // coding_mode scenarios open a browser surface instead of a terminal. Prompt
  // Engineering lessons reuse coding_mode with coding_kind/coding_spec.kind ===
  // 'prompt' to open the PromptPlayground; everything else opens the code IDE.
  // Hero packs set coding_mode; also open IDE when coding_spec.files exist for
  // coding technologies (JS/React/Java/HTML/shell) so mis-seeded rows still work.
  // pe-* labs ship a solution file graded by running the prompt through a stub model: they open the code IDE.
  const isPromptLab = isPromptPlaygroundLab(scenario)
  const codingTechSlugs = new Set([
    'javascript', 'react', 'java', 'html', 'shell-script', 'nodejs', 'typescript', 'python',
  ])
  const hasCodingSpecFiles = Array.isArray(scenario?.coding_spec?.files)
    && scenario.coding_spec.files.length > 0
  const isCodingLab = !isPromptLab && (
    Boolean(scenario?.coding_mode)
    || (codingTechSlugs.has(techSlugLc) && hasCodingSpecFiles)
  )

  // Hosted-as comes from the Lab Server persona (terminal banner + lab_hosts).
  // When Linux is hosted on VMware/AWS/Azure/GCP, surface Open <Console> so the
  // learner can see the SAME guest in that product UI.
  const hostPlatform = (
    session?.host_platform
    || session?.lab_hosts?.[0]?.host_platform
    || ''
  ).toLowerCase()
  const hostedAsLabel = session?.hosted_as || session?.lab_hosts?.[0]?.hosted_as || ''
  const scenarioSlug = scenario?.slug || ''
  // Open VMware only with explicit vmware_link — never from host-platform
  // rotation (linux/rhel labs rotate aws|vmware|azure|gcp and were advertising
  // unpaid consoles) or loose slug matches (e.g. Commvault "vmware-discovery").
  // Revenue lock: scenario link AND an active VMware/Datacenter subscription.
  const explicitVmwareScenario = scenario?.vmware_link === true
    || consolesInclude(scenario?.consoles, 'vmware')
  const vmwareServerHref = `/vmware/${sessionId}?scenario=${scenario?.slug || ''}`
  const showSimVmwareLink = canOpenCompanionConsole(techSubs, explicitVmwareScenario, 'vmware') && (
    isAwxLab || isMonitoringLab || isWindowsGuiLab || isCommvaultLab || isNetappLab || isDellemcLab || isTerraformSimLab
  )
  // Datacenter overlay only when the scenario opts in (not host flavor alone).
  const explicitDatacenterScenario = scenario?.datacenter_link === true
    || consolesInclude(scenario?.consoles, 'datacenter')
    || consolesInclude(scenario?.consoles, 'bmc')
    || techSlugLc === 'ai-infra'
  // ai-infra unlocks DC companion (same entitlement pattern as AWX) — BM/DCOps
  // workflows live inside AI Infra Engineering, not only the Datacenter tech sub.
  const canDatacenterCompanion = techSlugLc === 'ai-infra'
    || userHasTechAccess(techSubs, 'ai-infra')
    || userHasTechAccess(techSubs, 'datacenter')
  const showDatacenterLink = !hasTicketConsoles && !isDatacenterLab && explicitDatacenterScenario && (
    techSlugLc === 'ai-infra'
      ? canDatacenterCompanion
      : canOpenCompanionConsole(techSubs, true, 'datacenter')
  )
  // Locked chips: scenario needs the companion console but learner lacks the sub.
    && !canDatacenterCompanion && !showDatacenterLink
    && techSlugLc !== 'ai-infra'
  // Academy AWS packs grade via Lab Server FIXED-OK (terminal primary), but
  // entitled learners should still open the AWS Console as a companion so
  // EC2/S3/IAM practice matches the lab copy. Also surface when the Lab Server
  // is hosted on AWS (or Azure/GCP) so "Hosted as" matches a real Open link.
  const canAwsConsole = userHasTechAccess(techSubs, 'aws')
  const canAzureConsole = userHasTechAccess(techSubs, 'azure')
  const canGcpConsole = userHasTechAccess(techSubs, 'gcp')
  // AWX is Ansible's product surface — ai-infra alone must not unlock it (revenue).
  const canAwxConsole = userHasTechAccess(techSubs, 'ansible')
    || userHasTechAccess(techSubs, 'ansible-awx')

  const showHostedAwsLink = !hasTicketConsoles && !isAwsLab && canAwsConsole && (
    isAwsAcademyLab
    || hostPlatform === 'aws'
    || techSlugLc === 'aws'
    // Terraform labs are graded on their own modelled account inside the workspace IDE; a separate AWS console would show unrelated state.
    || scenario?.aws_link === true
    || consolesInclude(scenario?.consoles, 'aws')
    || managedCloudOf(scenario) === 'aws'
  )
  // Companion MAAS/LXD only when entitled to baremetal OR to the owning lab tech
  // (ai-infra / terraform / vyos). Scenario flags alone used to open unpaid consoles.
  const canBaremetalCompanion = userHasTechAccess(techSubs, 'baremetal')
    || userHasTechAccess(techSubs, 'ai-infra')
    || techSlugLc === 'ai-infra'
    || userHasTechAccess(techSubs, 'terraform')
    || techSlugLc === 'terraform'
    || isTerraformSimLab
    || (isVyosLab && (userHasTechAccess(techSubs, 'vyos') || techSlugLc === 'vyos'))
  const showHostedBaremetalLink = !hasTicketConsoles && !isBaremetalGuiLab && canBaremetalCompanion && (
    techSlugLc === 'ai-infra'
    || isVyosLab
    || scenario?.baremetal_link === true
    || consolesInclude(scenario?.consoles, 'baremetal')
    || consolesInclude(scenario?.consoles, 'maas')
    || consolesInclude(scenario?.consoles, 'lxd')
  )
  // Prefer dedicated LXD console whenever the lab is LXD-shaped — even if MAAS
  // is also primary (AI Infra GPU passthrough / batch jobs).
  const showLxdLink = !hasTicketConsoles && (
    consolesInclude(scenario?.consoles, 'lxd')
    || /lxd|lxc/.test((scenario?.slug || '').toLowerCase())
    || scenario?.lxd_link === true
    || (
      !isBaremetalGuiLab && (
        techSlugLc === 'ai-infra'
        || techSlugLc === 'lxd'
        || techSlugLc === 'baremetal'
        || consolesInclude(scenario?.consoles, 'baremetal')
      )
    )
  )
  const showHostedAzureLink = !hasTicketConsoles && !isAzureLab && canAzureConsole && (
    hostPlatform === 'azure' || techSlugLc === 'azure' || managedCloudOf(scenario) === 'azure'
  )
  const showHostedGcpLink = !hasTicketConsoles && !isGcpLab && canGcpConsole && (
    hostPlatform === 'gcp' || techSlugLc === 'gcp' || managedCloudOf(scenario) === 'gcp'
  )
  // When a dedicated console is primary, keep a visible "Lab console" chip so
  // learners never wonder where the GUI went (VMware-parity affordance).
  const primaryConsoleLabel = {
    aws: 'AWS Console',
    azure: 'Azure Portal',
    gcp: 'GCP Console',
    openstack: 'OpenStack Horizon',
    kubernetes: 'Kubernetes Console',
    k8s: 'Kubernetes Console',
    openshift: 'Kubernetes Console',
    docker: 'Docker Host Console',
    gpu: 'GPU Node Console',
    netlab: 'Network Lab Console',
    datacenter: 'Data Center Floor',
    soc: 'SOC Console',
    secops: 'Security Workbench',
    commvault: 'CommCell Console',
    netapp: 'ONTAP System Manager',
    dellemc: 'Dell EMC Unisphere',
    cicd: (scenario?.technology?.slug || '').toLowerCase() === 'gitops'
      || /gitops|academy-gitops/.test((scenario?.slug || '').toLowerCase())
      ? 'GitOps: Argo CD / Flux'
      : /github/.test((scenario?.slug || '').toLowerCase()) ? 'GitHub Actions' : 'CI/CD Pipeline',
    terraform: 'Terraform Workspace',
    awx: 'AWX',
    monitoring: 'Monitoring',
    otel: 'OpenTelemetry',
    mesh: 'Service Mesh',
    windows: 'Windows Server',
    peoplesoft: 'PeopleSoft',
    baremetal: 'Bare Metal',
  }[primarySimKind] || null
  const showVmwareCompanionLink = !hasTicketConsoles && !isVmwareLab && canOpenCompanionConsole(techSubs, explicitVmwareScenario, 'vmware')
  // Ansible terminal labs run playbooks from the shell, so the terminal stays
  // primary (we do NOT make them AWX-primary). Surface Open AWX for Ansible tech
  // labs (and explicit AWX/controller slugs) when the learner has ansible access.
  // ai-infra (+ consoles awx) always get Open AWX even on cross_technology packs;
  // other ansible labs still hide the chip on cross-tech to avoid chrome noise.
  const showAwxLink = !hasTicketConsoles && !isAwxLab && canAwxConsole
    && (
      techSlugLc === 'ai-infra'
      || consolesInclude(scenario?.consoles, 'awx')
      || (
        !isCrossTech && (
          scenario?.awx_link === true
          || scenario?.simulation_type === 'ansible'
          || scenario?.simulation_type === 'ansible-awx'
          || techSlugLc === 'ansible'
          || /(?:^|-)(awx|tower)(?:-|$)/i.test(scenarioSlug)
        )
      )
    )
  // YAML-driven companion set (entitlements still gate the chips below).
  const yamlCompanionChips = companionChipsFromConsoles(scenario?.consoles, { techSlug: techSlugLc })
  const showVyosLink = !hasTicketConsoles && (isVyosLab || yamlCompanionChips.includes('vyos'))
  const showPackerLink = !hasTicketConsoles && (isPackerLab || yamlCompanionChips.includes('packer'))
  // Plain helpers (not useCallback/useMemo): LabRunner early-returns while
  // loading/provisioning above this block, so hooks here would violate rules-of-hooks.
  const openCompanion = (kind) => {
    try {
      window.dispatchEvent(new CustomEvent('fixitlab:open-companion', { detail: { kind } }))
    } catch { /* ignore */ }
  }
  // Floating strip chips — always visible above fullscreen companions.
  const floatingCompanionChips = (() => {
    const ordered = []
    const add = (kind, ok) => { if (ok && !ordered.includes(kind)) ordered.push(kind) }
    add('vyos', showVyosLink)
    add('baremetal', showHostedBaremetalLink || isBaremetalGuiLab)
    add('lxd', showLxdLink)
    add('awx', showAwxLink || isAwxLab)
    add('packer', showPackerLink)
    add('datacenter', showDatacenterLink)
    add('terraform', isTerraformSimLab || yamlCompanionChips.includes('terraform'))
    add('aws', showHostedAwsLink || isAwsLab)
    add('azure', showHostedAzureLink || isAzureLab)
    add('gcp', showHostedGcpLink || isGcpLab)
    return ordered
  })()
  const activeCompanionKind = showVyosSim ? 'vyos'
    : showPackerSim ? 'packer'
    : showAwxSim ? 'awx'
    : showLxdSim ? 'lxd'
    : showBaremetalSim ? 'baremetal'
    : showDatacenterSim ? 'datacenter'
    : showTerraformSim ? 'terraform'
    : showAwsSim ? 'aws'
    : showAzureSim ? 'azure'
    : showGcpSim ? 'gcp'
    : (isSimPrimaryLab ? primarySimKind : null)
  const showFloatingCompanionStrip = floatingCompanionChips.length > 0 && (
    simOverlayOpen || isSimPrimaryLab || showPackerSim || showVyosSim || showAwxSim
    || showBaremetalSim || showLxdSim || showDatacenterSim || showTerraformSim
  )
  const vmwareWorkflowHint = showVmwareCompanionLink
    ? 'Use vCenter for hypervisor steps, then return here and rescan/reboot.'
    : ''

  const primarySimProps = {
    sessionId,
    scenario,
    embedded: true,
    // No Hints/Check/+30m/Stop/terminal handlers here: the strip above the console
    // has them, and passing them drew a second copy inside every console.
    onHideLabTerminal: () => setSimTerminalOpen(false),
    simTerminalOpen,
    terminalSession,
    terminalHost,
    blockedCommands: blockedCmds,
    isMobile,
    vmwareHref: showSimVmwareLink ? vmwareServerHref : null,
    welcomeHint: terminalHost === 'ssh_client'
      ? 'Connect manually: ssh -o StrictHostKeyChecking=no user@server-ip (see lab hosts in the sidebar)'
      : '',
  }
  const renderPrimarySim = () => {
    if (!primarySimKind) return null
    const isAws = primarySimKind === 'aws'
    const isTerraform = primarySimKind === 'terraform'
    return (
      <SimErrorBoundary
        // Remount the boundary + sim subtree from scratch after a reset so no
        // stale in-memory state survives into the retry.
        key={`${primarySimKind}:${simResetNonce}`}
        name={primarySimKind}
        title="Lab environment error"
        resetStorageKey={isAws || isTerraform ? awsSimStorageKey(useAuthStore.getState().user?.id) : undefined}
        // AWS: wipe persisted blob AND re-seed the live store, then remount.
        // Terraform: same — IDE embeds the AWS console store and can crash the same way.
        onResetStorage={isAws || isTerraform ? () => {
          hardResetAwsSim()
          try { resetTerraformAwsLabState() } catch { /* ignore */ }
          setSimResetNonce((n) => n + 1)
        } : undefined}
        onReset={() => setSimResetNonce((n) => n + 1)}
        autoResetStorageOnError={isAws || isTerraform}
      >
        <PrimaryLabSim
          kind={primarySimKind}
          embedded
          sessionId={sessionId}
          scenario={scenario}
          monitoringFlavor={monitoringFlavor}
          {...primarySimProps}
        />
      </SimErrorBoundary>
    )
  }

  const labUnavailable = session && !['RUNNING', 'PROVISIONING'].includes(session.status)

  if (labUnavailable) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center p-6">
        <div className="max-w-md text-center glass-card p-8 space-y-4">
          <XCircle size={40} className="text-accent-red mx-auto" />
          <h1 className="text-xl font-bold text-white">Lab environment is not available</h1>
          <p className="text-surface-400 text-sm">
            This lab session is {session.status?.toLowerCase() || 'unavailable'}. The terminal cannot be opened.
            Go back to the scenario and start the lab again.
          </p>
          <Link to={`/scenarios/${scenario?.slug || ''}`} className="block text-sm text-accent-cyan hover:underline mt-2">
            Back to scenario
          </Link>
        </div>
      </div>
    )
  }

  const remoteSshTargets = labHosts.filter(h => h.ip && h.name !== 'primary' && h.name !== 'ssh_client')
  const hasSshClient = labHosts.some(h => h.name === 'ssh_client')
  // SSH Client = empty jump-box shell (labuser@ssh-client). Never attach to a
  // lab server automatically — learner must ssh/telnet to targets by IP.
  const openSshClient = () => {
    if (!hasSshClient) {
      toast.error('SSH client not available for this lab', TOAST)
      return
    }
    // Use a sentinel so dual-pane labs switch to the jump box instead of
    // staying on primary (setTerminalHost alone is ignored while dual pane is up).
    setSshClientTarget({ jumpBox: true, name: 'ssh_client', role: 'SSH Client' })
    setTerminalHost('ssh_client')
    const hint = remoteSshTargets[0]
      ? `Jump box ready — try: ssh ${remoteSshTargets[0].ssh_user || 'root'}@${remoteSshTargets[0].ip}`
      : 'Jump box ready — use ssh/telnet/ping to reach lab servers by IP.'
    toast(hint, { ...TOAST, duration: 8000 })
  }

  // The CodingIDE grades on the backend through the SAME completion path as
  // ValidateLabView, so when it reports solved the scenario is already complete.
  // Here we only run the post-completion UI (toast, timer stop, lab close) —
  // mirroring handleValidate's success branch without re-validating.
  const handleCodingSolved = (result) => {
    setValidationResult(result)
    setSidebarTab('result')
    stopTimer()
    broadcastLabStopped(sessionId, 'completed', { closingDelayMs: LAB_CLOSE_SECONDS * 1000 })
    if (labChannelRef.current) {
      labChannelRef.current.postMessage({
        type: 'lab_stopped', sessionId, reason: 'completed',
        closingDelayMs: LAB_CLOSE_SECONDS * 1000,
      })
    }
    const slug = session?.scenario?.slug || session?.scenario_detail?.slug || ''
    scheduleLabClose(result, slug)
  }

  // Header controls for the two browser-surface layouts (Prompt Playground and
  // Coding IDE). Both return early, BEFORE the sidebar and the terminal action
  // bar render, so +30m and a way back to the scenario were unreachable there —
  // Stop was the only exit (audit L445/L450/L453).
  //
  // Deliberately NOT wired here:
  //  • onHints — opens the sidebar, which these layouts never mount; they have
  //    their own Hints button and drawer below.
  //  • onCheck — PromptPlayground's "Complete Lesson" and CodingIDE's Run/Check
  //    already grade on the backend and call onSolved. A header Check routed to
  //    handleValidate would be a SECOND, different grader: it could report a
  //    failure on a lesson the playground already passed, or overwrite a passed
  //    validationResult. Grading stays with the console that owns it.
  //
  // Back leaves the session RUNNING on purpose — it is "step away", not "quit".
  // Quitting is Stop, which goes through the confirm dialog and tears the
  // session down. The timer keeps burning either way, so the label says so.
  // The two browser-surface layouts have no sidebar, so their hints (the last one is the reference solution) open
  // in a drawer over the editor.
  const browserLabHeaderControls = (
    <>
      {!interviewMode && (hints.total_hints || 0) > 0 && (
        <button
          type="button"
          onClick={() => setBrowserHintsOpen((open) => !open)}
          aria-expanded={browserHintsOpen}
          className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-accent-amber/30 text-accent-amber hover:bg-accent-amber/10 text-xs"
        >
          <Lightbulb size={13} /> Hints ({hints.hints_used}/{hints.total_hints})
        </button>
      )}
      {!untimed && (
      <button
        type="button"
        onClick={handleExtendLab}
        disabled={extending || extensionsUsed >= EXTENSION_CAP}
        title={
          extensionsUsed >= EXTENSION_CAP
            ? 'No extensions left today (limit 2)'
            : extending
              ? 'Adding time…'
              : EXTENSION_CAP === Infinity ? 'Add 30 min' : `Add 30 min (${2 - extensionsUsed} left today)`
        }
        className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 hover:border-accent-cyan hover:text-accent-cyan disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:border-surface-600 disabled:hover:text-surface-200 text-xs"
      >
        <Clock size={13} /> +30m
      </button>
      )}
      <Link
        to={getLabExitPath(session, '', techSlugRef, scenarioSlugRef)}
        title={untimed ? "Back to this technology's labs. The lab stays as it is" : "Back to this technology's labs — the lab keeps running and the timer keeps counting"}
        className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 hover:border-accent-cyan hover:text-accent-cyan text-xs"
      >
        <ArrowLeft size={13} /> Labs
      </Link>
    </>
  )

  const browserHintsDrawer = browserHintsOpen && (
    <aside aria-label="Hints and solution" className="absolute right-0 top-11 bottom-0 z-40 w-full sm:w-[420px] overflow-y-auto bg-surface-900 border-l border-surface-700 p-3 space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-white">Hints. The last one is the reference solution.</p>
        <button type="button" onClick={() => setBrowserHintsOpen(false)} className="text-xs text-surface-400 hover:text-white">Close</button>
      </div>
      {normalizeHintTiers(hints).map((tier) => (
        <HintTierCard
          key={tier.order}
          tier={tier}
          collapsed={!!collapsedHints[tier.order]}
          feedback={hintFeedback[tier.order]}
          onCollapse={toggleHintCollapsed}
          onFeedback={markHintFeedback}
          onReveal={handleRevealHint}
        />
      ))}
    </aside>
  )

  // ── Prompt Engineering layout (rule-based AI practice console, free) ──
  if (isPromptLab) {
    return (
      <div className="fixed inset-0 sm:relative flex flex-col bg-surface-950 sm:min-h-0 sm:h-full z-20">
        <div className="shrink-0 flex items-center justify-between px-4 py-2 bg-surface-900 border-b border-surface-700/50">
          <div className="flex items-center gap-3 min-w-0">
            <Sparkles size={15} className="text-accent-purple shrink-0" />
            <h2 className="text-sm font-semibold text-white truncate max-w-[280px]">
              {scenario.title || 'Prompt Engineering'}
            </h2>
            <RuntimeBadge kind="simulated" />
            {scenario.difficulty && <span className={`badge-${scenario.difficulty} text-[10px] py-0`}>{scenario.difficulty}</span>}
          </div>
          <div className="flex items-center gap-2">
            <LabTimerBadge variant="desktop" />
            {pauseButton}
            {browserLabHeaderControls}
            <button
              onClick={() => setShowStopConfirm(true)}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-red-500/30 text-red-400 bg-red-500/10 hover:bg-red-500/20 text-xs"
            >
              <StopCircle size={13} /> Stop
            </button>
          </div>
        </div>
        {closingIn != null && (
          <div className="shrink-0 px-4 py-2 bg-accent-green/15 border-b border-accent-green/30 text-center text-sm text-accent-green font-medium animate-pulse">
            Lesson complete — closing in {closingIn}s…
          </div>
        )}
        {isPracticeLab && <PracticeBanner />}
      <ExamClock scenarioSlug={scenario.slug} />
      <ReportProblem scenario={scenario} session={session} />
        {browserHintsDrawer}
        <LazySimPanel
          Sim={LazyPromptPlayground}
          label="prompt playground"
          sessionId={sessionId}
          scenario={scenario}
          solved={solved}
          practice={isPracticeLab}
          onSolved={handleCodingSolved}
        />
        <ConfirmDialog
          open={showStopConfirm}
          onClose={() => !stopping && setShowStopConfirm(false)}
          title={stopping ? 'Stopping Lab...' : 'Exit Lesson?'}
          message={stopping ? 'Closing the practice console...' : 'Are you sure you want to exit? Your progress in this lesson will be lost.'}
          confirmLabel={stopping ? 'Exiting...' : 'Exit Lesson'}
          danger
          onConfirm={handleStop}
          loading={stopping}
        />
      </div>
    )
  }

  // ── Coding IDE layout (browser editor instead of terminal) ──
  if (isCodingLab) {
    return (
      <div className="fixed inset-0 sm:relative flex flex-col bg-surface-950 sm:min-h-0 sm:h-full z-20">
        <div className="shrink-0 flex items-center justify-between px-4 py-2 bg-surface-900 border-b border-surface-700/50">
          <div className="flex items-center gap-3 min-w-0">
            <h2 className="text-sm font-semibold text-white truncate max-w-[280px]">
              {scenario.title || 'Coding Challenge'}
            </h2>
            <RuntimeBadge kind="code" />
            {scenario.difficulty && <span className={`badge-${scenario.difficulty} text-[10px] py-0`}>{scenario.difficulty}</span>}
            {session?.jira_issue_key && (
              <JiraTicketLink
                issueKey={session.jira_issue_key}
                issueUrl={session.jira_issue_url || `/jira/${session.jira_issue_key}`}
                className="text-[10px]"
                // Opened from inside a running lab, so the ticket page can send
                // the learner back here instead of to /dashboard (audit L479).
                sessionId={sessionId}
              />
            )}
          </div>
          <div className="flex items-center gap-2">
            <LabTimerBadge variant="desktop" />
            {pauseButton}
            {browserLabHeaderControls}
            <button
              onClick={() => setShowStopConfirm(true)}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-red-500/30 text-red-400 bg-red-500/10 hover:bg-red-500/20 text-xs"
            >
              <StopCircle size={13} /> Stop
            </button>
          </div>
        </div>
        {closingIn != null && (
          <div className="shrink-0 px-4 py-2 bg-accent-green/15 border-b border-accent-green/30 text-center text-sm text-accent-green font-medium animate-pulse">
            Challenge solved — lab is closing in {closingIn}s…
          </div>
        )}
        {isPracticeLab && <PracticeBanner />}
      <ExamClock scenarioSlug={scenario.slug} />
      <ReportProblem scenario={scenario} session={session} />
        {browserHintsDrawer}
        <LazySimPanel
          Sim={LazyCodingIDE}
          label="coding IDE"
          sessionId={sessionId}
          scenario={scenario}
          solved={solved}
          practice={isPracticeLab}
          onSolved={handleCodingSolved}
        />
        <ConfirmDialog
          open={showStopConfirm}
          onClose={() => !stopping && setShowStopConfirm(false)}
          title={stopping ? 'Stopping Lab...' : 'Stop Lab?'}
          message={stopping ? 'Stopping lab environment...' : 'Are you sure you want to stop? Your progress will be lost.'}
          confirmLabel={stopping ? 'Stopping...' : 'Stop Lab'}
          danger
          onConfirm={handleStop}
          loading={stopping}
        />
      </div>
    )
  }

  return (
    <div
      className="fixed inset-0 sm:relative flex flex-col bg-surface-950 sm:min-h-0 sm:h-full z-20"
      style={{ '--lab-panel-left': !isMobile && sidebarOpen && !terminalFullscreen ? `calc(min(${panelWidth}px, 45vw) + 6px)` : '0px' }}
    >
      {/* Full-screen consoles cover the top bar, so keep the label on top of them too. */}
      {isSimulationLab && !isPracticeLab && <ChangeBar sessionId={sessionId} />}
      {simOverlayOpen && <RuntimeBadge kind={labRuntime({ session, scenario })} className="fixed bottom-7 left-1 z-[95] pointer-events-none" />}
      {/* Mobile top bar */}
      <div className="sm:hidden flex items-center justify-between px-3 py-2 bg-surface-900 border-b border-surface-700/50 shrink-0">
        <button type="button" aria-label="Open lab instructions" onClick={() => { setSidebarTab('instructions'); setSidebarOpen(true) }} className="p-1.5 text-surface-400">
          <PanelLeftOpen size={18} />
        </button>
        <p className="text-xs font-semibold text-white truncate flex-1 text-center px-2">{scenario.title || 'Lab'}</p>
        <LabTimerBadge variant="mobile-bar" />
      </div>
      {closingIn != null && (
        <div className="shrink-0 px-4 py-2 bg-accent-green/15 border-b border-accent-green/30 text-center text-sm text-accent-green font-medium animate-pulse">
          Lab is closing in {closingIn}s…
        </div>
      )}
      {isPracticeLab && <PracticeBanner />}
      <ExamClock scenarioSlug={scenario.slug} />
      <ReportProblem scenario={scenario} session={session} />
      {isPracticeLab && (
        // Full-screen consoles cover the banner above, so keep a label on top of them too.
        <div className="fixed bottom-1 left-1 z-[95] pointer-events-none rounded border border-amber-500/40 bg-surface-950/90 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
          Practice lab: not auto-scored
        </div>
      )}
      {/* Top bar - hidden on mobile where floating bar is used */}
      <div className="hidden sm:flex items-center justify-between px-4 py-2 bg-surface-900 border-b border-surface-700/50 shrink-0">
        <div className="flex items-center gap-3">
          <button
            onClick={() => {
              // Opening the panel must also drop fullscreen, otherwise the
              // fullscreen rule keeps the sidebar collapsed and the toggle
              // would look dead.
              const open = !sidebarOpen
              setSidebarOpen(open)
              if (open && terminalFullscreen) setTerminalFullscreen(false)
            }}
            type="button"
            aria-label={sidebarOpen && !terminalFullscreen ? 'Hide lab panel' : 'Show lab panel'}
            aria-expanded={sidebarOpen && !terminalFullscreen}
            title={sidebarOpen && !terminalFullscreen ? 'Hide lab panel' : 'Show lab panel'}
            className="inline-flex items-center gap-1.5 px-2 py-1.5 rounded-md border border-surface-700 text-xs text-surface-300 hover:text-white hover:border-surface-500 transition-colors"
          >
            {sidebarOpen && !terminalFullscreen ? <PanelLeftClose size={16} /> : <PanelLeftOpen size={16} />}
            <span className="hidden md:inline whitespace-nowrap">{sidebarOpen && !terminalFullscreen ? 'Hide panel' : 'Show panel'}</span>
          </button>
          <h2 className="text-sm font-semibold text-white truncate max-w-[280px]">
            {scenario.title || 'Lab Session'}
          </h2>
          <RuntimeBadge kind={labRuntime({ session, scenario })} />
          {scenario.difficulty && <span className={`badge-${scenario.difficulty} text-[10px] py-0`}>{scenario.difficulty}</span>}
          {session?.jira_issue_key && (
            <span
              className="flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-blue-500/10 border border-blue-500/20"
              title="Your incident ticket — see sidebar for details"
            >
              <JiraTicketLink
                issueKey={session.jira_issue_key}
                issueUrl={session.jira_issue_url || `/jira/${session.jira_issue_key}`}
                className="text-[10px]"
                // Opened from inside a running lab, so the ticket page can send
                // the learner back here instead of to /dashboard (audit L479).
                sessionId={sessionId}
              />
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <LabTimerBadge variant="desktop" />
          {pauseButton}
          {/* Save-for-later, right where the learner forms the intent (L2339).
              Deliberately not in the mobile bar — that row is already tight and
              this is a non-essential control. */}
          <button
            type="button"
            onClick={handleToggleBookmark}
            disabled={bookmarking}
            aria-pressed={bookmarked}
            aria-label={bookmarked ? 'Remove from bookmarks' : 'Bookmark this scenario'}
            className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-400 hover:text-accent-amber disabled:opacity-50 transition-colors"
            title={bookmarked ? 'Remove from bookmarks' : 'Bookmark this scenario'}
          >
            {bookmarked
              ? <Bookmark size={16} className="text-accent-amber fill-accent-amber" />
              : <BookmarkPlus size={16} />}
          </button>
          <button type="button" onClick={() => setShowShortcuts(true)} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-400 hover:text-white" title="Keyboard shortcuts" aria-label="Keyboard shortcuts">
            <Keyboard size={16} />
          </button>
        </div>
      </div>

      <div className="flex-1 flex overflow-hidden relative">
        {isMobile && sidebarOpen && (
          <button type="button" className={`fixed inset-0 bg-black/50 ${simOverlayOpen ? 'z-[81]' : 'z-30'} lg:hidden`} onClick={() => setSidebarOpen(false)} aria-label="Close sidebar" />
        )}
        <div className={`${
          isMobile
            ? `fixed inset-y-0 left-0 ${simOverlayOpen && sidebarOpen ? 'z-[82]' : 'z-40'} w-80 max-w-[85vw] transform transition-transform ${sidebarOpen && !terminalFullscreen ? 'translate-x-0' : '-translate-x-full'}`
            : ''
        } overflow-hidden border-r border-surface-700/50 bg-surface-900 shrink-0`}
          style={isMobile ? undefined : { width: sidebarOpen && !terminalFullscreen ? `min(${panelWidth}px, 45vw)` : 0 }}
          inert={sidebarOpen && !terminalFullscreen ? undefined : ''}
        >
          <div className="h-full flex flex-col" style={{ width: isMobile ? '20rem' : `min(${panelWidth}px, 45vw)` }}>
            {/* Tabs */}
            <div
              className="flex border-b border-surface-800"
              role="tablist"
              aria-label="Lab panel"
              tabIndex={-1}
              onKeyDown={(e) => {
                const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
                if (!step) return
                const tabs = [...e.currentTarget.querySelectorAll('[role="tab"]')]
                const next = tabs[(tabs.indexOf(e.target) + step + tabs.length) % tabs.length]
                e.preventDefault()
                next?.focus()
                next?.click()
              }}
            >
              {[
                { key: 'instructions', label: 'Info', icon: FileText },
                ...(Array.isArray(scenario?.objectives) && scenario.objectives.length > 0
                  ? [{ key: 'guided', label: 'Guided', icon: Sparkles }] : []),
                ...(scenario?.itsm_enabled ? [{ key: 'ticket', label: 'Ticket', icon: TicketIcon }] : []),
                { key: 'hints', label: 'Hints', icon: Lightbulb },
                { key: 'result', label: 'Result', icon: Target },
              ].map(({ key, label, icon: Icon }) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  id={`lab-tab-${key}`}
                  aria-selected={sidebarTab === key}
                  aria-controls="lab-tabpanel"
                  tabIndex={sidebarTab === key ? 0 : -1}
                  onClick={() => setSidebarTab(key)}
                  className={`flex-1 flex items-center justify-center gap-1.5 py-2.5 text-xs font-medium transition-colors ${
                    sidebarTab === key
                      ? 'text-accent-cyan border-b-2 border-accent-cyan'
                      : 'text-surface-500 hover:text-surface-300'
                  }`}
                ><Icon size={12} /> {label}</button>
              ))}
            </div>

            <div id="lab-tabpanel" role="tabpanel" aria-labelledby={`lab-tab-${sidebarTab}`} className="flex-1 overflow-y-auto p-4 space-y-4">
              {/* Instructions tab */}
              {sidebarTab === 'instructions' && (
                <>
                  {session?.jira_issue_key && (
                    <JiraTicketPanel
                      compact
                      hideHistory
                      ticket={jiraTicket || {
                        issue_key: session.jira_issue_key,
                        issue_url: session.jira_issue_url,
                        run_count: session.jira_run_count || 1,
                      }}
                      comments={jiraComments}
                      onComment={handleJiraComment}
                      commenting={false}
                      pendingReply={jiraPendingReply}
                    />
                  )}
                  <LabTopology hosts={labHosts} />
                  <div>
                    <h3 className="text-xs font-semibold text-surface-400 uppercase tracking-wider mb-2">Description</h3>
                    {(() => {
                      // Lab briefs are written as "CONTEXT: … ENVIRONMENT: …": show them as sections, not one block.
                      const sections = parseScenarioSections(scenario.description || '')
                      if (!sections) {
                        return <p className="text-sm text-surface-300 leading-relaxed whitespace-pre-line">{scenario.description || 'Fix the broken server.'}</p>
                      }
                      return Object.entries(sections).map(([label, body]) => (
                        <div key={label} className="mb-3">
                          <p className="text-[11px] font-semibold uppercase tracking-wide text-surface-500 m-0 mb-1">{label}</p>
                          <p className="text-sm text-surface-300 leading-relaxed whitespace-pre-line m-0">{body}</p>
                        </div>
                      ))
                    })()}
                  </div>
                  {scenario.objectives && scenario.objectives.length > 0 && (
                    <div>
                      <h3 className="text-xs font-semibold text-surface-400 uppercase tracking-wider mb-2">
                        Acceptance checklist
                        {Array.isArray(validationResult?.checklist) && (
                          <span className="ml-2 normal-case tracking-normal font-normal text-surface-500">
                            {validationResult.checklist.filter((c) => c.done).length}/{validationResult.checklist.length}
                          </span>
                        )}
                      </h3>
                      {Array.isArray(scenario.objectives) ? (
                        <ul className="space-y-1.5">
                          {scenario.objectives.map((obj, i) => {
                            const text = typeof obj === 'string' ? obj : JSON.stringify(obj)
                            const fromApi = Array.isArray(validationResult?.checklist)
                              ? validationResult.checklist.find((c) => c.id === `obj-${i}` || c.text === text)
                              : null
                            const done = Boolean(
                              fromApi?.done
                              || validationResult?.passed
                              || guidedDone[i],
                            )
                            return (
                              <li key={i} className="flex items-start gap-2 text-sm text-surface-300">
                                {done ? (
                                  <CheckCircle2 size={12} className="text-accent-green mt-0.5 shrink-0" />
                                ) : (
                                  <span className="w-3 h-3 mt-0.5 shrink-0 rounded-full border border-surface-600" />
                                )}
                                <span className={done ? 'text-surface-200' : ''}>
                                  {text}
                                  {!done && fromApi?.detail && (
                                    <span className="block text-[11px] text-surface-500 mt-0.5">Still to do: {fromApi.detail}</span>
                                  )}
                                </span>
                              </li>
                            )
                          })}
                        </ul>
                      ) : (
                        <p className="text-sm text-surface-300 whitespace-pre-wrap">{scenario.objectives}</p>
                      )}
                      {!validationResult?.passed && (
                        <p className="text-[11px] text-surface-500 mt-2">
                          Items tick off as Check Solution confirms them. Run Check after each fix.
                        </p>
                      )}
                    </div>
                  )}
                  {scenario.initial_state && (
                    <div>
                      <h3 className="text-xs font-semibold text-surface-400 uppercase tracking-wider mb-2">Initial State</h3>
                      <div className="bg-surface-950 rounded p-3 text-xs font-mono text-surface-400 whitespace-pre-wrap border border-surface-800">
                        {scenario.initial_state}
                      </div>
                    </div>
                  )}

                  {(scenario.lab_mode === 'simulation' || session?.provider === 'simulation') && (
                    <>
                      <SimLabTips scenario={scenario} />
                      <DevOpsNetworkingSimToolkit scenario={scenario} onRunCommand={sendSimCommand} />
                    </>
                  )}

                  {/* Reminder to stop lab */}
                  <div className="mt-4 bg-accent-amber/5 border border-accent-amber/20 rounded-lg p-3">
                    <div className="flex items-start gap-2">
                      <StopCircle size={14} className="text-accent-amber mt-0.5 shrink-0" />
                      <div>
                        <p className="text-xs font-medium text-accent-amber">Please stop the lab once you are done</p>
                        <p className="text-[11px] text-surface-500 mt-0.5">{untimed ? 'No time limit. Pause the lab to come back to it, or Stop it when you are finished.' : 'Click the "Stop" button when finished to free up resources. Labs auto-terminate after the time limit expires.'}</p>
                      </div>
                    </div>
                  </div>
                </>
              )}

              {/* ITSM (ServiceNow-style) ticket tab */}
              {sidebarTab === 'ticket' && (
                <>
                  {itsmTicket ? (
                    <ItsmTicketPanel
                      ticket={itsmTicket}
                      meta={itsmMeta}
                      config={itsmConfig}
                      busy={itsmBusy}
                      onTransition={handleItsmTransition}
                      onTransfer={handleItsmTransfer}
                      onRaiseSubTicket={handleItsmRaiseSubTicket}
                    />
                  ) : (
                    <div className="text-center py-8 text-surface-500">
                      <TicketIcon size={28} className="mx-auto mb-2 opacity-40" />
                      <p className="text-sm">Opening your ServiceNow ticket…</p>
                      <p className="text-[11px] mt-1">If this persists, restart the lab from the scenario page.</p>
                    </div>
                  )}
                  <div className="mt-3 bg-accent-cyan/5 border border-accent-cyan/20 rounded-lg p-3">
                    <p className="text-[11px] text-surface-400 leading-relaxed">
                      <span className="font-medium text-surface-300">How this works:</span> raise a sub-ticket to an
                      assisting team (e.g. Storage for a disk). The team actions it and the change lands on this
                      server — for a disk, run a SCSI rescan (<code className="text-accent-cyan">echo "- - -" &gt; /sys/class/scsi_host/host0/scan</code>)
                      or reboot to see the new <code className="text-accent-cyan">/dev/sdX</code>, then continue your fix.
                    </p>
                  </div>
                </>
              )}

              {/* Guided tab — beginner walkthrough, separate from costed hints */}
              {sidebarTab === 'guided' && (() => {
                const steps = buildGuidedSteps(scenario)
                const total = steps.length
                const idx = Math.min(guidedStep, total - 1)
                const step = steps[idx]
                const StepIcon = step.icon || Target
                const stepHint = hints.revealed.find(h => h.order === Math.max(1, Math.min(idx, hints.total_hints || 1)))
                const completedCount = steps.filter((_, stepIdx) => guidedDone[stepIdx] || (validationResult?.passed && stepIdx === total - 1)).length
                return (
                  <div className="space-y-4">
                    <div>
                      <div className="flex items-center justify-between mb-2">
                        <span className="text-xs font-semibold text-surface-400 uppercase tracking-wider">
                          Guided step → verify
                        </span>
                        <span className="text-[11px] text-surface-500 tabular-nums">{completedCount}/{total} verified</span>
                      </div>
                      <div className="h-1.5 rounded-full bg-surface-800 overflow-hidden">
                        <div
                          className="h-full bg-accent-cyan transition-all duration-300"
                          style={{ width: `${Math.round((completedCount / total) * 100)}%` }}
                        />
                      </div>
                      <div className="mt-3 grid grid-cols-5 gap-1.5">
                        {steps.map((s, stepIdx) => (
                          <button
                            key={`${s.title}-${stepIdx}`}
                            type="button"
                            onClick={() => setGuidedStep(stepIdx)}
                            title={s.title}
                            className={`h-2 rounded-full transition-colors ${
                              stepIdx === idx
                                ? 'bg-accent-cyan'
                                : guidedDone[stepIdx] || (validationResult?.passed && stepIdx === total - 1)
                                  ? 'bg-accent-green'
                                  : 'bg-surface-700 hover:bg-surface-600'
                            }`}
                          />
                        ))}
                      </div>
                    </div>

                    <div className="rounded-lg bg-surface-800/60 border border-surface-700/60 p-3">
                      <div className="flex items-center gap-2 mb-1.5">
                        <StepIcon size={13} className={`${step.accent || 'text-accent-cyan'} shrink-0`} />
                        <span className={`text-xs font-semibold ${step.accent || 'text-accent-cyan'}`}>{step.title}</span>
                      </div>
                      <p className="text-sm text-surface-200 leading-relaxed">
                        {step.body}
                      </p>
                    </div>

                    <div className="rounded-lg bg-surface-900/70 border border-surface-800 p-3">
                      <div className="text-xs font-semibold text-surface-300 mb-2">Do this now</div>
                      <ol className="space-y-2">
                        {(step.actions || []).map((action, actionIdx) => (
                          <li key={`${idx}-${actionIdx}`} className="flex gap-2 text-sm text-surface-300 leading-relaxed">
                            <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface-800 text-[10px] font-semibold text-surface-400">
                              {actionIdx + 1}
                            </span>
                            <span className="min-w-0 flex-1">{/^(Try|Run):/i.test(action) ? (
                              <>
                                <span className="text-surface-500">{action.split(':')[0]}: </span>
                                <code className="rounded bg-surface-950 px-1.5 py-0.5 text-[12px] text-accent-cyan break-all">{commandFromAction(action)}</code>
                              </>
                            ) : action}</span>
                            {commandFromAction(action) && (
                              <button
                                type="button"
                                onClick={() => sendSimCommand(commandFromAction(action))}
                                title={terminalReady[terminalHost] ? 'Run in terminal' : 'Terminal is connecting — this will run once it is ready'}
                                className={`shrink-0 rounded-md border px-2 py-1 text-[10px] font-semibold ${terminalReady[terminalHost] ? 'border-accent-cyan/25 bg-accent-cyan/10 text-accent-cyan hover:bg-accent-cyan/20' : 'border-surface-700 bg-surface-800/60 text-surface-400 hover:text-accent-cyan'}`}
                              >
                                Run
                              </button>
                            )}
                          </li>
                        ))}
                      </ol>
                    </div>

                    <div className="rounded-lg bg-surface-800/50 border border-surface-700/60 p-3">
                      <div className="flex items-center gap-2 mb-1.5">
                        <CheckCircle2 size={12} className={guidedDone[idx] || validationResult?.passed ? 'text-accent-green' : 'text-surface-500'} />
                        <span className="text-xs font-semibold text-surface-300">Step verification</span>
                      </div>
                      <p className="text-xs text-surface-500 leading-relaxed">
                        {idx < total - 1
                          ? 'Confirm you have evidence for this step before continuing. This is a learning gate, not a score penalty.'
                          : 'Final verification runs the real lab checker and updates your score.'}
                      </p>
                    </div>

                    {!interviewMode && (
                      stepHint ? (
                        <div className="rounded-lg bg-surface-800 p-3 border border-accent-amber/10">
                          <div className="flex items-center gap-2 mb-1.5">
                            <Lightbulb size={12} className="text-accent-amber" />
                            <span className="text-xs font-semibold text-accent-amber">How to do it</span>
                            <span className="text-[10px] text-surface-600">(-{stepHint.penalty} pts)</span>
                          </div>
                          <p className="text-sm text-surface-300 leading-relaxed">{stepHint.content}</p>
                        </div>
                      ) : (hints.next_available && hints.hints_used < (hints.total_hints || 5)) ? (
                        <button
                          onClick={handleRevealHint}
                          className="w-full py-2.5 rounded-lg text-sm font-medium bg-accent-amber/10 text-accent-amber border border-accent-amber/20 hover:bg-accent-amber/20 transition-all"
                        >
                          Show me how (reveal step help)
                        </button>
                      ) : (
                        <p className="text-[11px] text-surface-500 text-center">
                          No extra help for this step — try it in the terminal, then Check.
                        </p>
                      )
                    )}

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setGuidedStep(s => Math.max(0, s - 1))}
                        disabled={idx === 0}
                        className="flex-1 py-2 rounded-lg text-sm font-medium border border-surface-700 text-surface-300 disabled:opacity-40 hover:bg-surface-800 transition-colors"
                      >
                        Back
                      </button>
                      {idx < total - 1 ? (
                        <button
                          onClick={() => handleGuidedStepVerify(idx, total)}
                          disabled={validating}
                          className="flex-1 py-2 rounded-lg text-sm font-semibold bg-accent-cyan/15 text-accent-cyan border border-accent-cyan/25 hover:bg-accent-cyan/25 transition-colors flex items-center justify-center gap-1.5 disabled:opacity-50"
                        >
                          <CheckCircle2 size={14} />
                          {step.verifyLabel || 'Verify step'}
                        </button>
                      ) : (
                        <button
                          onClick={handleValidate}
                          disabled={validating}
                          className="flex-1 py-2 rounded-lg text-sm font-semibold bg-accent-green/15 text-accent-green border border-accent-green/25 hover:bg-accent-green/25 transition-colors disabled:opacity-50 flex items-center justify-center gap-1.5"
                        >
                          {validating ? <span className="w-3 h-3 border-2 border-accent-green border-t-transparent rounded-full animate-spin" /> : <CheckCircle2 size={14} />}
                          {step.verifyLabel || 'Run Check Solution'}
                        </button>
                      )}
                    </div>
                    <p className="text-[11px] text-surface-600 text-center">
                      Work through each goal in the terminal. You can switch to free-form anytime via the Info tab.
                    </p>
                  </div>
                )
              })()}

              {/* Hints tab */}
              {sidebarTab === 'hints' && (
                <>
                  {interviewMode && (
                    <div className="mb-4 p-3 rounded-lg bg-accent-purple/10 border border-accent-purple/20">
                      <p className="text-xs font-semibold text-accent-purple flex items-center gap-1.5">
                        <Sparkles size={12} /> Interview mode
                      </p>
                      <p className="text-[11px] text-surface-400 mt-1">
                        Standard hints are disabled. AI coaching gives directional guidance without spoilers.
                      </p>
                    </div>
                  )}
                  {interviewMode ? null : normalizeHintTiers(hints).length > 0 ? (
                    <div className="space-y-3">
                      <div className="rounded-lg bg-surface-800/60 border border-surface-700 p-3">
                        <p className="text-xs font-semibold text-white mb-1">Progressive walkthrough</p>
                        <p className="text-[11px] text-surface-400 leading-relaxed">
                          Start with investigation, unlock diagnostics second, and reveal the exact fix only when you need it.
                        </p>
                      </div>
                      {normalizeHintTiers(hints).map((tier) => (
                        <HintTierCard
                          key={tier.order}
                          tier={tier}
                          collapsed={!!collapsedHints[tier.order]}
                          feedback={hintFeedback[tier.order]}
                          onCollapse={toggleHintCollapsed}
                          onFeedback={markHintFeedback}
                          onReveal={handleRevealHint}
                        />
                      ))}
                    </div>
                  ) : (
                    <div className="text-center py-8">
                      <Lightbulb size={24} className="mx-auto text-surface-700 mb-2" />
                      <p className="text-sm text-surface-500">No hints available yet</p>
                      <p className="text-xs text-surface-600 mt-1">Use the guided steps and validation output to keep moving.</p>
                    </div>
                  )}

                  {!hints.next_available && !interviewMode && hints.total_hints > 0 && (
                    <p className="text-xs text-surface-600 text-center mt-3">All hints revealed</p>
                  )}

                  {/* Ask AI coaching hint */}
                  <div className="mt-4 rounded-lg p-px" style={{ background: 'linear-gradient(135deg, #06b6d4, #8b5cf6, #06b6d4)' }}>
                    <div className="rounded-[7px] bg-surface-900 p-3">
                      <div className="flex items-center justify-between mb-2">
                        <span className="text-xs font-semibold text-accent-cyan flex items-center gap-1.5">
                          <Sparkles size={12} /> AI Coaching
                        </span>
                        {aiCreditsRemaining != null && (
                          <span className="text-[10px] text-surface-500">{aiCreditsRemaining} credits left</span>
                        )}
                      </div>
                      <p className="text-[11px] text-surface-400 mb-2.5">
                        Get a personalized coaching nudge without revealing the full solution.
                        {!IS_DESKTOP && aiCreditsRemaining == null && <span className="text-surface-500"> (costs 1 credit)</span>}
                      </p>
                      {aiHint ? (
                        <div className="rounded-md bg-accent-cyan/5 border border-accent-cyan/20 p-2.5 text-xs text-surface-200 leading-relaxed whitespace-pre-wrap">
                          {aiHint}
                        </div>
                      ) : null}
                      <button
                        onClick={handleAiHint}
                        disabled={aiHintLoading}
                        className="mt-2.5 w-full py-2 rounded-md text-xs font-medium text-white disabled:opacity-50 flex items-center justify-center gap-1.5"
                        style={{ background: 'linear-gradient(135deg, #0891b2, #7c3aed)' }}
                      >
                        {aiHintLoading ? (
                          <span className="w-3 h-3 border-2 border-white border-t-transparent rounded-full animate-spin" />
                        ) : (
                          <Sparkles size={12} />
                        )}
                        {aiHint ? 'Ask Again' : 'Ask AI'}
                      </button>
                    </div>
                  </div>
                </>
              )}

              {/* Result tab */}
              {sidebarTab === 'result' && (
                <>
                  {!validationResult ? (
                    <div className="text-center py-8">
                      <Target size={24} className="mx-auto text-surface-700 mb-2" />
                      <p className="text-sm text-surface-500">Click "Check Solution" when ready</p>
                    </div>
                  ) : validationResult.passed ? (
                    <div className="space-y-4">
                      <div className="text-center py-4">
                        <div className="w-16 h-16 rounded-full bg-accent-green/10 border-2 border-accent-green/30 flex items-center justify-center mx-auto mb-3">
                          <Sparkles size={28} className="text-accent-green" />
                        </div>
                        <h3 className="text-lg font-bold text-accent-green mb-1">Challenge Solved!</h3>
                        <p className="text-sm text-surface-400">{validationResult.message}</p>
                        {closingIn != null && (
                          <p className="text-sm text-accent-amber mt-2 font-medium">
                            Lab is closing in {closingIn} seconds…
                          </p>
                        )}
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div className="bg-surface-800/50 rounded-lg p-3 text-center">
                          <Trophy size={16} className="text-accent-amber mx-auto mb-1" />
                          <p className="text-xl font-bold text-accent-amber">{validationResult.score}</p>
                          <p className="text-[10px] text-surface-500 uppercase">Score</p>
                        </div>
                        <div className="bg-surface-800/50 rounded-lg p-3 text-center">
                          <Timer size={16} className="text-accent-cyan mx-auto mb-1" />
                          <p className="text-xl font-bold text-white">
                            {validationResult.time_taken ? `${Math.floor(validationResult.time_taken / 60)}m ${validationResult.time_taken % 60}s` : '—'}
                          </p>
                          <p className="text-[10px] text-surface-500 uppercase">Time</p>
                        </div>
                      </div>

                      {validationResult.output && (
                        <div>
                          <h4 className="text-xs font-semibold text-surface-400 uppercase mb-1">Output</h4>
                          <pre className="text-xs text-accent-green bg-surface-950 rounded p-3 overflow-x-auto whitespace-pre-wrap border border-surface-800">
                            {validationResult.output}
                          </pre>
                        </div>
                      )}

                      {validationResult.jira_pending_close && session?.jira_issue_key && (
                        <div className="border-t border-surface-800 pt-4">
                          <JiraTicketPanel
                            compact
                            ticket={jiraTicket || { issue_key: session.jira_issue_key, issue_url: session.jira_issue_url }}
                            comments={jiraComments}
                            onTransition={handleJiraTransition}
                            onComment={handleJiraComment}
                            transitioning={jiraTransitioning}
                            pendingReply={jiraPendingReply}
                          />
                        </div>
                      )}

                      {/* Review your own run. Opens beside the lab on purpose —
                          it is mid-close-countdown and navigating away
                          would lose the rest of this panel. */}
                      {replayAvailable && (
                        <div className="border-t border-surface-800 pt-4">
                          <a
                            href={`/session-replay/${sessionId}`}
                            onClick={inPanel(() => openReplayPanel(sessionId))}
                            className="flex items-center justify-center gap-1.5 w-full px-3 py-2 rounded-md border border-surface-600 text-surface-200 hover:border-accent-cyan hover:text-accent-cyan text-xs font-medium transition-colors"
                          >
                            <Eye size={13} /> Replay this session
                          </a>
                          <p className="text-[10px] text-surface-500 text-center mt-1.5">
                            Step back through every command you ran.
                          </p>
                        </div>
                      )}

                      {/* Scenario star rating */}
                      <div className="border-t border-surface-800 pt-4">
                        {hasRated ? (
                          <p className="text-xs text-accent-green text-center font-medium">Thanks for your rating!</p>
                        ) : (
                          <div>
                            <p className="text-xs text-surface-400 text-center mb-2">Rate this scenario</p>
                            <div className="flex items-center justify-center gap-1">
                              {[1, 2, 3, 4, 5].map((star) => (
                                <button
                                  key={star}
                                  type="button"
                                  disabled={ratingSubmitting}
                                  onClick={() => handleRatingSubmit(star)}
                                  onMouseEnter={() => setRatingHover(star)}
                                  onMouseLeave={() => setRatingHover(0)}
                                  className="text-2xl leading-none transition-transform hover:scale-110 disabled:opacity-50"
                                  aria-label={`Rate ${star} star${star !== 1 ? 's' : ''}`}
                                >
                                  <span className={star <= (ratingHover || rating) ? 'text-accent-amber' : 'text-surface-500'}>
                                    ★
                                  </span>
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>

                      <AfterSolveReview sessionId={sessionId} />

                      {validationResult.solution && (
                        <div className="border-t border-surface-800 pt-4">
                          <h4 className="text-xs font-semibold text-accent-green uppercase mb-2 flex items-center gap-1">
                            <Eye size={12} /> Solution Explanation
                          </h4>
                          <SolutionText text={validationResult.solution} />
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-4">
                      <div className="text-center py-4">
                        <div className="w-16 h-16 rounded-full bg-accent-red/10 border-2 border-accent-red/30 flex items-center justify-center mx-auto mb-3">
                          <XCircle size={28} className="text-accent-red" />
                        </div>
                        <h3 className="text-lg font-bold text-accent-red mb-1">
                          {validationResult.expired ? 'Time Expired' : 'Not Quite'}
                        </h3>
                        <p className="text-sm text-surface-400">
                          {validationResult.expired
                            ? 'Time ran out. Review the solution below.'
                            : 'Check the output below and keep trying.'}
                        </p>
                      </div>
                      {validationResult.output && !validationResult.expired &&
                        validationResult.output !== 'NO_VALIDATION_SCRIPT' && (
                        <div>
                          <h4 className="text-xs font-semibold text-accent-red uppercase mb-2 flex items-center gap-1">
                            <AlertTriangle size={12} /> What's still failing
                          </h4>
                          <pre className="text-xs text-accent-red bg-surface-950 rounded p-3 overflow-x-auto whitespace-pre-wrap border border-surface-800">
                            {validationResult.output}
                          </pre>
                        </div>
                      )}
                      {Array.isArray(scenario.objectives) && scenario.objectives.length > 0 && !validationResult.expired && (
                        <div className="border-t border-surface-800 pt-4">
                          <h4 className="text-xs font-semibold text-surface-400 uppercase mb-2 flex items-center gap-1">
                            <Target size={12} /> Acceptance checklist
                          </h4>
                          <ul className="space-y-1.5">
                            {(validationResult.checklist || scenario.objectives.map((obj, i) => ({
                              id: `obj-${i}`,
                              text: typeof obj === 'string' ? obj : JSON.stringify(obj),
                              done: false,
                            }))).map((item) => (
                              <li key={item.id || item.text} className="flex items-start gap-2 text-sm text-surface-300">
                                {item.done ? (
                                  <CheckCircle2 size={12} className="text-accent-green mt-0.5 shrink-0" />
                                ) : (
                                  <span className="w-3.5 h-3.5 mt-0.5 shrink-0 rounded-full border border-surface-600" />
                                )}
                                <span>{item.text}</span>
                              </li>
                            ))}
                          </ul>
                          <p className="text-[11px] text-surface-500 mt-2">
                            Fix the failures above, then run Check again — confirmed items stay ticked.
                          </p>
                        </div>
                      )}
                      {validationResult.solution && (
                        <div className="border-t border-surface-800 pt-4">
                          <h4 className="text-xs font-semibold text-accent-amber uppercase mb-2 flex items-center gap-1">
                            <Eye size={12} /> Solution
                          </h4>
                          <SolutionText text={validationResult.solution} />
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>

        {!isMobile && sidebarOpen && !terminalFullscreen && (
          <ResizeHandle label="Resize lab panel" value={panelWidth} min={280} max={640} onChange={setPanelWidth} />
        )}

        <div className="flex-1 flex flex-col min-h-0 min-w-0 overflow-hidden relative">
        {isSimPrimaryLab ? (
          <>
            {/* Companion tool strip — primary GUI labs previously hid Open AWX /
                AWS / VMware / Terminal controls that live on the non-primary
                terminal action bar. Keep a compact always-visible strip. */}
            <div className="shrink-0 flex flex-wrap items-center gap-1.5 px-2 py-1.5 bg-surface-900 border-b border-surface-800 text-[10px]">
              {primaryConsoleLabel && (
                <span
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-accent-cyan/40 text-accent-cyan bg-accent-cyan/10 font-semibold"
                  title="Primary lab console for this scenario"
                >
                  Lab: {primaryConsoleLabel}
                </span>
              )}
              {hostedAsLabel && (
                <span
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 font-medium max-w-[min(100%,28rem)] truncate"
                  title={hostedAsLabel}
                >
                  {hostedAsLabel}
                </span>
              )}
              {/* Always-visible lab chrome — AWX/Bare Metal/DC primary labs hide the
                  terminal action bar, so Hints/Check/+30m/Stop must live here. */}
              <div className="flex items-center gap-1 lab-chrome-actions">
                <LabChromeControls
                  onHints={simChromeProps.onHints}
                  onCheck={simChromeProps.onCheck}
                  onExtend={simChromeProps.onExtend}
                  onStop={simChromeProps.onStop}
                  hintsLabel={simChromeProps.hintsLabel}
                  checkDisabled={simChromeProps.checkDisabled}
                  extendDisabled={simChromeProps.extendDisabled}
                  checkDisabledReason={simChromeProps.checkDisabledReason}
                  extendDisabledReason={simChromeProps.extendDisabledReason}
                  showTimer={false}
                  buttonClass="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 hover:border-accent-cyan hover:text-accent-cyan text-[10px] font-medium"
                  primaryClass="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-emerald-500/40 text-emerald-300 bg-emerald-500/10 hover:bg-emerald-500/20 text-[10px] font-semibold"
                />
              </div>
              <button
                type="button"
                onClick={() => setSimTerminalOpen((v) => !v)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 hover:border-accent-cyan hover:text-accent-cyan"
                title="Toggle lab terminal"
              >
                <Terminal size={12} /> {simTerminalOpen ? 'Hide terminal' : 'Lab terminal'}
              </button>
              {showSimVmwareLink && (
                <a
                  href={vmwareServerHref}
                  onClick={inPanel(() => openVmwarePanelFromHref(vmwareServerHref))}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-[#4fa7e8]/50 text-[#4fa7e8] bg-[#4fa7e8]/10 hover:bg-[#4fa7e8]/20 font-semibold"
                  title={(isNetappLab || isDellemcLab) ? 'The same ESXi hosts and datastores in vCenter — changes on the array show there live' : 'Same server in VMware — add disk/NIC, then return and rescan'}
                >
                  <ExternalLink size={12} /> Open VMware
                </a>
              )}
              {showHostedAwsLink && (
                <button
                  type="button"
                  onClick={() => setShowAwsSim(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(255,153,0,.5)', color: '#ff9900', background: 'rgba(255,153,0,.12)' }}
                  title="Same guest in AWS Console"
                >
                  <ExternalLink size={12} /> Open AWS
                </button>
              )}
              {showHostedAzureLink && (
                <button
                  type="button"
                  onClick={() => setShowAzureSim(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(0,120,212,.5)', color: '#50e6ff', background: 'rgba(0,120,212,.12)' }}
                  title="Same guest in Azure Portal"
                >
                  <ExternalLink size={12} /> Open Azure
                </button>
              )}
              {showHostedGcpLink && (
                <button
                  type="button"
                  onClick={() => setShowGcpSim(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(66,133,244,.5)', color: '#8ab4f8', background: 'rgba(66,133,244,.12)' }}
                  title="Same guest in GCP Console"
                >
                  <ExternalLink size={12} /> Open GCP
                </button>
              )}
              {showDatacenterLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('datacenter')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(249,115,22,.5)', color: '#fb923c', background: 'rgba(249,115,22,.12)' }}
                  title="Same server in the data center — reseat NIC/disk, power, firmware"
                >
                  <ExternalLink size={12} /> Open Datacenter
                </button>
              )}
              {showAwxLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('awx')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(238,0,0,.45)', color: '#ff6b6b', background: 'rgba(238,0,0,.12)' }}
                >
                  <ExternalLink size={12} /> Open AWX
                </button>
              )}
              {showHostedBaremetalLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('baremetal')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(13,148,136,.45)', color: '#2dd4bf', background: 'rgba(13,148,136,.14)' }}
                  title="Open MAAS — works with VyOS PXE, LXD, AWX, Datacenter"
                >
                  <ExternalLink size={12} /> Open MAAS
                </button>
              )}
              {showLxdLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('lxd')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(233,84,32,.45)', color: '#E95420', background: 'rgba(233,84,32,.12)' }}
                  title="Open LXD console — instances, profiles, storage, cluster"
                >
                  <ExternalLink size={12} /> Open LXD
                </button>
              )}
              {showVyosLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('vyos')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(234,179,8,.45)', color: '#facc15', background: 'rgba(234,179,8,.12)' }}
                  title="VyOS router console — configure/commit underlay for MAAS PXE"
                >
                  <Terminal size={12} /> Open VyOS
                </button>
              )}
              {showPackerLink && (
                <button
                  type="button"
                  onClick={() => openCompanion('packer')}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(2,168,239,.45)', color: '#02A8EF', background: 'rgba(2,168,239,.12)' }}
                  title="Open Packer workspace — edit .pkr.hcl, validate, build, publish to MAAS"
                >
                  <ExternalLink size={12} /> Open Packer
                </button>
              )}
              {isTerraformSimLab && (
                <button
                  type="button"
                  onClick={() => setShowTerraformSim(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold"
                  style={{ borderColor: 'rgba(124,58,237,.45)', color: '#a78bfa', background: 'rgba(124,58,237,.14)' }}
                  title="Open Terraform workspace IDE"
                >
                  <ExternalLink size={12} /> Open Terraform
                </button>
              )}
              {isMonitoringLab && (
                <button
                  type="button"
                  onClick={() => setShowMonitoringSim(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-accent-amber/40 text-accent-amber bg-accent-amber/10 font-semibold"
                >
                  <ExternalLink size={12} /> Monitoring
                </button>
              )}
            </div>
            <SimWithTerminal
              open={simTerminalOpen}
              onToggle={() => setSimTerminalOpen((v) => !v)}
              sessionId={sessionId}
              terminalSession={terminalSession}
              terminalHost={terminalHost}
              blockedCommands={blockedCmds}
              isMobile={isMobile}
              welcomeHint={primarySimProps.welcomeHint}
            >
              {renderPrimarySim()}
            </SimWithTerminal>
          </>
        ) : (
        <>
        {isCrossTechMonitoringSplit && (
          <div className="shrink-0 h-[min(48vh,440px)] min-h-[220px] border-b border-surface-800 flex flex-col overflow-hidden">
            <LazySimPanel
              Sim={LazyMonitoringSimulator}
              label="monitoring"
              sessionId={sessionId}
              scenario={scenario}
              flavor={crossTechMonitoringFlavor}
              embedded
              {...simChromeProps}
            />
          </div>
        )}
        {/* Fullscreen restore tab — collapses the side panel and lets the lab
            fill the width. Click to exit fullscreen and bring the panel back. */}
        {terminalFullscreen && !isMobile && (
          <button
            type="button"
            onClick={() => { setTerminalFullscreen(false); setSidebarOpen(true) }}
            title="Exit fullscreen — show side panel"
            aria-label="Exit fullscreen and show side panel"
            className="absolute left-0 top-1/2 -translate-y-1/2 z-30 flex items-center gap-1 pl-1 pr-2 py-3 rounded-r-lg bg-surface-800/90 border border-l-0 border-surface-600 text-surface-300 hover:text-accent-cyan hover:border-accent-cyan shadow-lg backdrop-blur-sm"
          >
            <ChevronRight size={16} />
          </button>
        )}
        {/* Terminal action bar — above xterm */}
        <div className="shrink-0 flex flex-wrap items-center gap-1.5 sm:gap-2 px-2 py-2 bg-surface-900 border-b border-surface-800 text-[10px] sm:text-xs">
          {hostedAsLabel && (
            <span
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-600 text-surface-200 font-medium max-w-[min(100%,28rem)] truncate"
              title={hostedAsLabel}
            >
              {hostedAsLabel}
            </span>
          )}
          {/* Wayfinding only — the actual tool buttons render as the inline
              controls below. The journey strip used to ALSO render clickable
              vCenter/Monitoring/AWX chips, which duplicated those buttons (a
              VMware button appeared on every VM-backed lab). It now shows just
              the Terminal indicator + workflow hint so there are no duplicates. */}
          {(showVmwareCompanionLink || isVmwareLab || isMonitoringLab || isAwxLab || showAwxLink) && (
            <LabJourneyStrip
              sessionId={sessionId}
              scenarioSlug={scenario?.slug}
              showTerminal
              terminalActive={!isSimPrimaryLab || simTerminalOpen}
              guideText={vmwareWorkflowHint}
              className="mr-1"
            />
          )}
          {useDualPane && (
            <span className="text-accent-purple font-medium mr-1">Dual terminal</span>
          )}
          {isVmwareLab && (
            <Link
              to={`/vmware/${sessionId}`}
              onClick={inPanel(() => openVmwarePanel(sessionId, scenario?.slug))}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-[#4fa7e8]/40 text-[#4fa7e8] bg-[#4fa7e8]/10 hover:bg-[#4fa7e8]/20 text-[10px] font-medium"
            >
              <ExternalLink size={12} /> Open vCenter
            </Link>
          )}
          {showHostedAwsLink && (
            <button
              type="button"
              onClick={() => setShowAwsSim(true)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold text-[10px]"
              style={{ borderColor: 'rgba(255,153,0,.5)', color: '#ff9900', background: 'rgba(255,153,0,.12)' }}
            >
              <ExternalLink size={12} /> Open AWS
            </button>
          )}
          {showHostedAzureLink && (
            <button
              type="button"
              onClick={() => setShowAzureSim(true)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold text-[10px]"
              style={{ borderColor: 'rgba(0,120,212,.5)', color: '#50e6ff', background: 'rgba(0,120,212,.12)' }}
            >
              <ExternalLink size={12} /> Open Azure
            </button>
          )}
          {showHostedGcpLink && (
            <button
              type="button"
              onClick={() => setShowGcpSim(true)}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-semibold text-[10px]"
              style={{ borderColor: 'rgba(66,133,244,.5)', color: '#8ab4f8', background: 'rgba(66,133,244,.12)' }}
            >
              <ExternalLink size={12} /> Open GCP
            </button>
          )}
          {showVmwareCompanionLink && (
            <Link
              to={`/vmware/${sessionId}?scenario=${scenario?.slug || ''}`}
              onClickCapture={inPanel(() => openVmwarePanel(sessionId, scenario?.slug))}
              onClick={() => toast('After changing VMware hardware, return to the terminal and rescan or reboot so the guest sees it.', { icon: 'i', duration: 7000, ...TOAST })}
              title="This server also lives in VMware. Open vCenter to perform the hypervisor-side step (e.g. add a disk), then return here and rescan/reboot."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-[#4fa7e8]/50 text-[#4fa7e8] bg-[#4fa7e8]/10 hover:bg-[#4fa7e8]/20 text-[10px] font-semibold"
            >
              <ExternalLink size={12} /> Open VMware
            </Link>
          )}
          {showDatacenterLink && (
            <button
              type="button"
              onClick={() => openCompanion('datacenter')}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(249,115,22,.5)', color: '#fb923c', background: 'rgba(249,115,22,.12)' }}
              title="Same server in the data center — reseat NIC/disk, power, firmware"
            >
              <ExternalLink size={12} /> Open Datacenter
            </button>
          )}
          {isCrossTechMonitoring && !isCrossTechMonitoringSplit && (
            <button
              type="button"
              onClick={() => setShowMonitoringSim(true)}
              title="Open Grafana/Prometheus — VMware-created hosts appear as scrape targets"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-[#f7913b]/50 text-[#f7913b] bg-[#f7913b]/10 text-[10px] font-semibold"
            >
              <ExternalLink size={12} /> Open Grafana (cross-tech)
            </button>
          )}
          {isCrossTechMonitoringSplit && (
            <span className="text-[10px] text-[#f7913b] font-medium px-2 py-1 rounded border border-[#f7913b]/30 bg-[#f7913b]/10">
              Grafana embedded above terminal
            </span>
          )}
          {isMonitoringLab && (
            <button
              type="button"
              onClick={() => setShowMonitoringSim(true)}
              title="Open Grafana + Prometheus to investigate dashboards, panels, targets, alert rules, and run PromQL. Apply the fix in the terminal, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: `${monitoringFlavor === 'prometheus' ? '#e6522c' : '#f7913b'}66`,
                       color: monitoringFlavor === 'prometheus' ? '#e6522c' : '#f7913b',
                       background: `${monitoringFlavor === 'prometheus' ? '#e6522c' : '#f7913b'}1a` }}
            >
              <ExternalLink size={12} /> Open {monitoringFlavor === 'prometheus' ? 'Prometheus' : 'Grafana'}
            </button>
          )}
          {isNmapLab && (
            <button
              type="button"
              onClick={() => setShowNmapSim(true)}
              title="Open the in-app Nmap scanner to discover hosts, scan ports, fingerprint services and OS, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(74,222,128,.4)', color: '#4ade80', background: 'rgba(74,222,128,.1)' }}
            >
              <ExternalLink size={12} /> Open Nmap
            </button>
          )}
          {isWiresharkLab && (
            <button
              type="button"
              onClick={() => setShowWiresharkSim(true)}
              title="Open the in-app Wireshark capture to set capture/display filters, follow TCP streams, and mark packets, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(76,141,255,.4)', color: '#4c8dff', background: 'rgba(76,141,255,.1)' }}
            >
              <ExternalLink size={12} /> Open Wireshark
            </button>
          )}
          {isDataDashboardLab && (
            <button
              type="button"
              onClick={() => setShowDataDashboardSim(true)}
              title="Open the in-app data dashboard builder to pick a dimension, measure, aggregation, filter and chart type, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(52,211,153,.4)', color: '#34d399', background: 'rgba(52,211,153,.1)' }}
            >
              <ExternalLink size={12} /> Open Dashboard
            </button>
          )}
          {isAgentLab && (
            <button
              type="button"
              onClick={() => setShowAgentSim(true)}
              title="Open the in-app agent workflow builder: add trigger/LLM/tool/MCP/transform/condition/output nodes, wire them on the canvas, configure each node, run the workflow to see the execution trace + final output, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(167,139,250,.45)', color: '#a78bfa', background: 'rgba(167,139,250,.12)' }}
            >
              <ExternalLink size={12} /> Open Agent Builder
            </button>
          )}
          {isWindowsGuiLab && (
            <button
              type="button"
              onClick={() => setShowWindowsSim(true)}
              title="Open the in-app Windows Server desktop: sign in, then use Server Manager, Active Directory Users and Computers, Windows Update, and the Services console to perform the fix, then Check Solution."
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(0,120,212,.45)', color: '#3a9bdc', background: 'rgba(0,120,212,.14)' }}
            >
              <ExternalLink size={12} /> Open Windows Server
            </button>
          )}
          {isPeopleSoftLab && (
            <button
              type="button"
              onClick={() => setShowPeopleSoftSim(true)}
              title="Open Oracle PeopleSoft PIA"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(199,70,52,.45)', color: '#e07a5f', background: 'rgba(199,70,52,.14)' }}
            >
              <ExternalLink size={12} /> Open PeopleSoft
            </button>
          )}
          {showAwxLink && (
            <button
              type="button"
              onClick={() => openCompanion('awx')}
              title="Open Ansible AWX / Tower — run this playbook as a job template from the controller (login: lab_awx / lab_awx@123)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(238,0,0,.45)', color: '#ff6b6b', background: 'rgba(238,0,0,.12)' }}
            >
              <ExternalLink size={12} /> Open AWX
            </button>
          )}
          {/* AWS for terraform / academy uses showHostedAwsLink ("Open AWS") — do not duplicate. */}
          {isTerraformSimLab && (
            <button
              type="button"
              onClick={() => setShowAzureSim(true)}
              title="Open Azure Portal — verify VMs created by Terraform apply (azurerm_*)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(0,120,212,.5)', color: '#50b0f0', background: 'rgba(0,120,212,.12)' }}
            >
              <ExternalLink size={12} /> Azure Portal
            </button>
          )}
          {isTerraformSimLab && (
            <button
              type="button"
              onClick={() => setShowGcpSim(true)}
              title="Open Google Cloud Console — verify instances created by Terraform apply (google_*)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(66,133,244,.5)', color: '#8ab4f8', background: 'rgba(66,133,244,.12)' }}
            >
              <ExternalLink size={12} /> GCP Console
            </button>
          )}
          {isTerraformSimLab && (
            <Link
              to={`/vmware/${sessionId}?scenario=${scenario?.slug || ''}`}
              onClick={inPanel(() => openVmwarePanel(sessionId, scenario?.slug))}
              title="Open VMware vSphere — verify VMs created by Terraform apply (vsphere_*)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(113,175,229,.5)', color: '#71afe5', background: 'rgba(113,175,229,.12)' }}
            >
              <ExternalLink size={12} /> Open VMware
            </Link>
          )}
          {isTerraformSimLab && (
            <button
              type="button"
              onClick={() => setShowTerraformSim(true)}
              title="Open Terraform workspace IDE"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(124,58,237,.45)', color: '#a78bfa', background: 'rgba(124,58,237,.14)' }}
            >
              <ExternalLink size={12} /> Open Terraform
            </button>
          )}
          {isPackerLab && (
            <button
              type="button"
              onClick={() => openCompanion('packer')}
              title="Open Packer workspace — edit .pkr.hcl, validate, and build (CVE gate → MAAS)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(2,168,239,.45)', color: '#02A8EF', background: 'rgba(2,168,239,.12)' }}
            >
              <ExternalLink size={12} /> Open Packer
            </button>
          )}
          {isDevOpsPipelineLab && !isSimPrimaryLab && (
            <button
              type="button"
              onClick={() => setShowCicdSim(true)}
              title="Open CI/CD pipeline — build, test, SonarQube, Argo CD deploy"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(56,189,248,.45)', color: '#38bdf8', background: 'rgba(56,189,248,.12)' }}
            >
              <ExternalLink size={12} /> CI/CD Pipeline
            </button>
          )}
          {isBaremetalGuiLab && (
            <button
              type="button"
              onClick={() => openCompanion('baremetal')}
              title="Open MAAS / LXD / KVM bare metal console"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(13,148,136,.45)', color: '#2dd4bf', background: 'rgba(13,148,136,.14)' }}
            >
              <ExternalLink size={12} /> Open MAAS
            </button>
          )}
          {showHostedBaremetalLink && (
            <button
              type="button"
              onClick={() => openCompanion('baremetal')}
              title="Open MAAS — enlist, commission, deploy (works with VyOS PXE underlay, LXD, AWX, Datacenter)"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(13,148,136,.45)', color: '#2dd4bf', background: 'rgba(13,148,136,.14)' }}
            >
              <ExternalLink size={12} /> Open MAAS
            </button>
          )}
          {showLxdLink && (
            <button
              type="button"
              onClick={() => openCompanion('lxd')}
              title="Open LXD console — instances, profiles, storage, cluster"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(233,84,32,.45)', color: '#E95420', background: 'rgba(233,84,32,.12)' }}
            >
              <ExternalLink size={12} /> Open LXD
            </button>
          )}
          {showVyosLink && (
            <button
              type="button"
              onClick={() => openCompanion('vyos')}
              title="VyOS router console — configure/commit underlay for MAAS PXE"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border text-[10px] font-semibold"
              style={{ borderColor: 'rgba(234,179,8,.45)', color: '#facc15', background: 'rgba(234,179,8,.12)' }}
            >
              <Terminal size={12} /> Open VyOS
            </button>
          )}
          {isSimulationLab && (
            <>
              <SimLabQuickActions
                scenario={scenario}
                labHosts={labHosts}
                activeHost={terminalHost}
                onSendCommand={sendSimCommand}
              />
              <button
                type="button"
                onClick={() => setShowSimWizard(true)}
                className="inline-flex items-center gap-1 px-2 py-1.5 rounded-md border border-indigo-500/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 text-[10px] font-medium"
                title="Step-by-step disk, NIC, SSH, firewall, and MySQL wizards"
              >
                <Wand2 size={12} /> Wizards
              </button>
            </>
          )}
          {!useDualPane && labHosts.length > 1 && (
            <span className="text-surface-500 mr-0.5 hidden sm:inline">Shell:</span>
          )}
          {!useDualPane && (labHosts.length > 0 ? labHosts : [{ name: 'primary', role: 'Primary' }]).map(h => (
            <button
              key={h.name}
              type="button"
              onClick={() => {
                if (h.name !== terminalHost) {
                  setTerminalHost(h.name)
                  setSshClientTarget(null)
                }
              }}
              className={`px-2.5 py-1.5 rounded-md border font-medium ${terminalHost === h.name ? 'border-accent-cyan text-accent-cyan bg-accent-cyan/10' : 'border-surface-700 text-surface-400 hover:border-surface-600'}`}
              title={h.name === 'ssh_client' ? 'Empty jump-box shell — ssh/telnet to lab servers by IP' : undefined}
            >
              {h.role === 'SSH Client' || h.name === 'ssh_client' ? 'SSH Client' : (h.role || h.name)}
            </button>
          ))}
          {useDualPane && hasSshClient && (
            <button
              type="button"
              onClick={() => openSshClient()}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-700 text-surface-300 hover:border-accent-cyan hover:text-accent-cyan bg-surface-800/50"
              title="Open empty SSH jump-box terminal — then ssh/telnet to lab servers"
            >
              <Terminal size={12} /> SSH Client
            </button>
          )}
          {terminalHost === 'ssh_client' && remoteSshTargets.length > 0 && (
            <span className="text-[10px] text-surface-500 hidden sm:inline">
              jump box — try: {remoteSshTargets.map((h) => `ssh ${h.ssh_user || 'root'}@${h.ip}`).join(' · ')}
            </span>
          )}
          <div className="w-px h-6 bg-surface-700 mx-0.5 hidden sm:block" />
          <button
            onClick={() => setTerminalFullscreen(p => {
              const next = !p
              // Entering fullscreen hides the side panel; exiting restores it.
              setSidebarOpen(next ? false : true)
              return next
            })}
            className={`flex items-center gap-1 px-2.5 py-1.5 rounded-md border ${
              terminalFullscreen
                ? 'border-accent-cyan/40 text-accent-cyan bg-accent-cyan/10'
                : 'border-surface-700 text-surface-300 hover:border-accent-cyan hover:text-accent-cyan'
            }`}
            title="Toggle fullscreen — hide side panel (F)"
          >
            {terminalFullscreen ? <PanelLeftOpen size={12} /> : <Terminal size={12} />}
            {terminalFullscreen ? 'Exit Full' : 'Fullscreen'}
          </button>
          <button
            onClick={() => { setSidebarTab('hints'); setSidebarOpen(true) }}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-700 text-surface-300 hover:border-accent-amber hover:text-accent-amber"
          >
            <Lightbulb size={12} /> Hints ({hints.hints_used}/{hints.total_hints})
          </button>
          <button
            onClick={handleValidate}
            disabled={validating || solved || isPracticeLab}
            title={isPracticeLab ? PRACTICE_NOTE : undefined}
            className={`flex items-center gap-1 px-2.5 py-1.5 rounded-md border font-medium disabled:opacity-50 ${
              solved ? 'border-accent-green/30 text-accent-green bg-accent-green/10' : 'border-accent-cyan/40 text-accent-cyan bg-accent-cyan/10 hover:bg-accent-cyan/20'
            }`}
          >
            {validating ? (
              <span className="w-3 h-3 border-2 border-current border-t-transparent rounded-full animate-spin" />
            ) : (
              <CheckCircle2 size={12} />
            )}
            Check
          </button>
          {!untimed && extensionsUsed < EXTENSION_CAP && (
            <button
              onClick={handleExtendLab}
              disabled={extending}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-accent-cyan/30 text-accent-cyan bg-accent-cyan/10 hover:bg-accent-cyan/20 disabled:opacity-50"
              title={EXTENSION_CAP === Infinity ? 'Add 30 min' : `Add 30 min (${2 - extensionsUsed} left today)`}
            >
              {extending ? (
                <span className="w-3 h-3 border-2 border-current border-t-transparent rounded-full animate-spin" />
              ) : (
                <Clock size={12} />
              )}
              +30m
            </button>
          )}
          <button
            onClick={() => setShowStopConfirm(true)}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-red-500/30 text-red-400 bg-red-500/10 hover:bg-red-500/20"
          >
            <StopCircle size={12} /> Stop
          </button>
        </div>
        {/* Terminal */}
        <div className="flex-1 bg-surface-950 relative min-h-0 overflow-hidden flex flex-col pb-[calc(3.75rem+env(safe-area-inset-bottom,0px))] sm:pb-0">
          {useDualPane && !sshClientTarget && (
            <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-surface-800">
              {dualHosts.map(h => (
                <LabTerminal
                  key={h.name}
                  ref={(el) => { terminalRefs.current[h.name] = el }}
                  sessionId={sessionId}
                  session={terminalSession}
                  hostKey={h.name}
                  label={`${h.role || h.name} (${h.ip || 'sim'})`}
                  isMobile={isMobile}
                  blockedCommands={blockedCmds}
                  className="h-full"
                  layoutKey={`${session?.status}-${session?.container_id || ''}-${showTerraformSim}`}
                  onReady={() => handleTerminalReady(h.name)}
                />
              ))}
            </div>
          )}
          {!useDualPane && !sshClientTarget && (
            <LabTerminal
              key={`${sessionId}:${terminalHost}`}
              ref={(el) => { terminalRefs.current[terminalHost] = el }}
              sessionId={sessionId}
              session={terminalSession}
              hostKey={terminalHost}
              label={terminalHost !== 'primary' ? `${labHosts.find(h => h.name === terminalHost)?.role || terminalHost}` : ''}
              isMobile={isMobile}
              blockedCommands={blockedCmds}
              className="flex-1 min-h-0"
              layoutKey={`${session?.status}-${session?.container_id || ''}-${showTerraformSim}`}
              welcomeHint={terminalHost === 'ssh_client'
                ? (remoteSshTargets[0]
                  ? `Jump box — try: ssh -o StrictHostKeyChecking=no ${remoteSshTargets[0].ssh_user || 'root'}@${remoteSshTargets[0].ip}`
                  : 'Jump box — use ssh/telnet/ping to reach lab servers by IP')
                : ''}
              onReady={() => handleTerminalReady(terminalHost)}
            />
          )}
          {sshClientTarget && (
            <div className={`${useDualPane ? 'flex-1' : 'flex-1'} min-h-0 ${useDualPane ? 'border-t border-accent-cyan/30' : ''}`}>
              <div className="flex items-center justify-between px-2 py-1 bg-surface-900 border-b border-surface-800">
                <span className="text-[10px] text-accent-cyan font-medium">
                  {sshClientTarget.jumpBox
                    ? 'SSH Jump Box (labuser@ssh-client) — empty shell; ssh/telnet/ping manually'
                    : `SSH Client (labuser) → ${sshClientTarget.role || sshClientTarget.name}`}
                </span>
                <button type="button" onClick={() => setSshClientTarget(null)} className="text-[10px] text-surface-400 hover:text-white">Close</button>
              </div>
              <LabTerminal
                key={`${sessionId}:ssh_client-jump`}
                ref={(el) => { terminalRefs.current.ssh_client = el }}
                sessionId={sessionId}
                session={terminalSession}
                hostKey="ssh_client"
                isMobile={isMobile}
                blockedCommands={blockedCmds}
                className="h-[calc(100%-1.75rem)]"
                welcomeHint={
                  sshClientTarget.jumpBox
                    ? (remoteSshTargets[0]
                      ? `Empty jump box — try: ssh -o StrictHostKeyChecking=no ${remoteSshTargets[0].ssh_user || 'root'}@${remoteSshTargets[0].ip}`
                      : 'Empty jump box — use ssh/telnet/ping to reach lab servers by IP')
                    : `Type: ssh -o StrictHostKeyChecking=no ${sshClientTarget.ssh_user || 'root'}@${sshClientTarget.ip}`
                }
                onReady={() => handleTerminalReady('ssh_client')}
              />
            </div>
          )}
          {!isSimPrimaryLab && (
            <LabBackendTerminalStatusBar
              host={labHosts.find(h => h.name === terminalHost) || labHosts[0]}
              hint={useDualPane ? 'Dual terminal — shared lab state' : '↑/↓ history · Tab completion · VMware disk labs: rescan after vCenter add'}
            />
          )}
        </div>
        </>
        )}
        </div>
      </div>

      {/* Mobile: floating terminal input bar */}
      {showMobileInput && (!isSimPrimaryLab || simTerminalOpen) && (
        <div className="sm:hidden fixed bottom-14 inset-x-0 bg-surface-950/95 border-t border-accent-cyan/30 px-3 py-2 flex gap-2 z-40 backdrop-blur-sm">
          <input aria-label="Type command and press Enter"
            autoFocus
            type="text"
            value={mobileInput}
            onChange={e => setMobileInput(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter' && mobileInput.trim()) {
                sendToHostTerminal(mobileInput, terminalHost)
                setMobileInput('')
              }
            }}
            placeholder="Type command and press Enter…"
            className="flex-1 bg-surface-800 text-white text-sm rounded px-3 py-1.5 border border-surface-600 focus:border-accent-cyan focus:outline-none font-mono"
          />
          <button
            onClick={() => {
              if (!mobileInput.trim()) return
              sendToHostTerminal(mobileInput, terminalHost)
              setMobileInput('')
            }}
            className="px-3 py-1.5 bg-accent-cyan text-surface-950 rounded text-sm font-medium"
          >Run</button>
          {/* The desktop shell does not let pages read the clipboard; paste into the field with the keyboard. */}
          {!IS_DESKTOP && (
            <button onClick={() => navigator.clipboard.readText().then(t => setMobileInput(prev => prev + t)).catch(() => {})}
              className="px-2 py-1.5 bg-surface-700 rounded text-surface-300 text-sm">Paste</button>
          )}
          <button onClick={() => setShowMobileInput(false)} className="p-1.5 text-surface-400">✕</button>
        </div>
      )}

      {/* Mobile: floating action bar.
          z-[85] is deliberate and load-bearing: companion consoles render at
          z-[80] (companionOverlayClass) and CompanionToolStrip sits at z-[90].
          At the old z-30 this bar — which owns Instructions / Hints / Check /
          Stop on a phone — was buried the moment any companion console opened,
          leaving a fullscreen simulator with no way to check or stop the lab.
          The sidebar already escalates to z-[70] in the same situation; this bar
          was simply missed. Keep it between the overlay and the tool strip. */}
      <div className="sm:hidden fixed bottom-0 inset-x-0 bg-surface-900 border-t border-surface-700/50 px-2 py-2 flex items-center justify-around z-[85] pb-[max(0.5rem,env(safe-area-inset-bottom))]">
        <LabTimerBadge variant="mobile-float" />
        <button onClick={() => { setSidebarTab('instructions'); setSidebarOpen(p => !p) }}
          className="p-2 text-surface-400 hover:text-white" aria-label="Instructions">
          <FileText size={20} />
        </button>
        <button onClick={toggleHints}
          className="p-2 text-surface-400 hover:text-accent-amber" aria-label="Hints">
          <Lightbulb size={20} />
        </button>
        {hasSshClient && (
          <button
            onClick={() => openSshClient()}
            className="p-2 text-surface-400 hover:text-accent-cyan"
            aria-label="SSH client jump box"
            title="Empty SSH jump box — then ssh/telnet to lab servers"
          >
            <Terminal size={20} />
          </button>
        )}
        <button onClick={handleValidate} disabled={validating || solved || isPracticeLab}
          className="p-3 bg-accent-cyan rounded-full text-surface-950" aria-label="Check solution">
          <CheckCircle2 size={22} />
        </button>
        <button onClick={() => setShowStopConfirm(true)}
          className="p-2 text-surface-400 hover:text-accent-red" aria-label="Stop lab">
          <StopCircle size={20} />
        </button>
        <button
          onClick={() => isSimPrimaryLab ? setSimTerminalOpen(p => !p) : setShowMobileInput(p => !p)}
          className={`p-2 ${(isSimPrimaryLab ? simTerminalOpen : showMobileInput) ? 'text-accent-cyan' : 'text-surface-400 hover:text-white'}`}
          aria-label={isSimPrimaryLab ? 'Toggle terminal' : 'Terminal input'}
        >
          <Keyboard size={20} />
        </button>
      </div>

      {/* Stop confirmation dialog */}
      <ConfirmDialog
        open={showStopConfirm}
        onClose={() => !stopping && setShowStopConfirm(false)}
        title={stopping ? "Stopping Lab..." : "Stop Lab?"}
        message={stopping
          ? (isCloudLab ? "Terminating cloud server — please wait..." : "Stopping lab environment...")
          : "Are you sure you want to stop? Your progress will be lost and the environment will be terminated."
        }
        confirmLabel={stopping ? "Stopping..." : "Stop Lab"}
        danger
        onConfirm={handleStop}
        loading={stopping}
      />

      {isSimulationLab && (
        <SimLabWizard
          open={showSimWizard}
          onClose={() => setShowSimWizard(false)}
          scenario={scenario}
          labHosts={labHosts}
          onSendCommand={sendSimCommand}
        />
      )}

      {/* Grafana / Prometheus simulator — full-screen overlay opened from the
          toolbar. The learner inspects dashboards/panels/targets/alerts + runs
          PromQL here, applies the documented config fix in the terminal, then
          runs Check Solution (which grades via check.sh, never auto-passes). */}
      {(isMonitoringLab || (isCrossTechMonitoring && !isCrossTechMonitoringSplit)) && !isSimPrimaryLab && showMonitoringSim && (
        <div className={companionOverlayClass}>
          <div className="h-full overflow-auto">
            <LazySimPanel
              Sim={LazyMonitoringSimulator}
              label="monitoring"
              sessionId={sessionId}
              scenario={scenario}
              flavor={monitoringFlavor}
              embedded={false}
            onExit={() => setShowMonitoringSim(false)}
            onToggleTerminal={() => setShowMonitoringSim(false)}
              {...simChromeProps}
            />
          </div>
        </div>
      )}

      {/* Nmap scanner — full-screen overlay opened from the toolbar. The learner
          crafts scans (targets + flags), reads back discovered hosts/ports/
          versions/OS, then runs Check Solution (graded via the engine). */}
      {isNmapLab && !isSimPrimaryLab && showNmapSim && (
        <div className={companionOverlayClass}>
          <div className="h-full overflow-auto">
            <LazySimPanel Sim={LazyNmapSimulator} label="nmap" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowNmapSim(false)}
            onToggleTerminal={() => setShowNmapSim(false)} {...simChromeProps} />
          </div>
        </div>
      )}

      {/* Wireshark capture — full-screen overlay opened from the toolbar. The
          learner sets capture/display filters, follows TCP streams, marks
          packets, then runs Check Solution (graded via the engine). */}
      {isWiresharkLab && !isSimPrimaryLab && showWiresharkSim && (
        <div className={companionOverlayClass}>
          <div className="h-full overflow-auto">
            <LazySimPanel Sim={LazyWiresharkSimulator} label="wireshark" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowWiresharkSim(false)}
            onToggleTerminal={() => setShowWiresharkSim(false)} {...simChromeProps} />
          </div>
        </div>
      )}

      {/* Data Science dashboard builder — full-screen overlay opened from the
          toolbar. The learner picks dimension/measure/aggregation/filter/chart,
          sees the engine-computed series rendered as a chart + table, then runs
          Check Solution (graded via validate_datascience_lab). */}
      {isDataDashboardLab && !isSimPrimaryLab && showDataDashboardSim && (
        <div className={companionOverlayClass}>
          <div className="h-full overflow-auto">
            <LazySimPanel Sim={LazyDataDashboardSimulator} label="data dashboard" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowDataDashboardSim(false)}
            onToggleTerminal={() => setShowDataDashboardSim(false)} {...simChromeProps} />
          </div>
        </div>
      )}

      {/* AI Agent / Workflow builder — full-screen overlay opened from the
          toolbar. The learner builds/fixes an n8n-style node graph (palette →
          canvas → config panel), runs it to see the deterministic execution
          trace + final output, then runs Check Solution (graded via
          validate_aiml_lab on the engine). */}
      {isAgentLab && !isSimPrimaryLab && showAgentSim && (
        <div className={companionOverlayClass}>
          <div className="h-full overflow-auto">
            <LazySimPanel Sim={LazyAgentWorkflowSimulator} label="AI agent" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowAgentSim(false)}
            onToggleTerminal={() => setShowAgentSim(false)} {...simChromeProps} />
          </div>
        </div>
      )}

      {/* Windows Server GUI — full-screen overlay opened from the toolbar. The
          learner signs in, then uses Server Manager / Active Directory Users and
          Computers / Windows Update / Services to perform the fix, then runs
          Check Solution (graded via validate_windows_lab on the engine). */}
      {isWindowsGuiLab && !isSimPrimaryLab && showWindowsSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel Sim={LazyWindowsServerSimulator} label="Windows Server" sessionId={sessionId} scenario={scenario} embedded
            onExit={() => setShowWindowsSim(false)}
            onToggleTerminal={() => setShowWindowsSim(false)} {...simChromeProps} />
        </div>
      )}

      {isPeopleSoftLab && !isSimPrimaryLab && showPeopleSoftSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel Sim={LazyPeopleSoftSimulator} label="PeopleSoft" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowPeopleSoftSim(false)}
            onToggleTerminal={() => setShowPeopleSoftSim(false)} {...simChromeProps} />
        </div>
      )}

      {showAwxSim && (showAwxLink || isAwxLab) && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyAwxSimulator}
            label="AWX"
            sessionId={sessionId}
            scenario={scenario}
            // Fill the overlay flex column — nested `fixed` inside MAAS/lab chrome
            // was clipping Lab buttons to half the viewport on companion open.
            embedded
            onExit={() => setShowAwxSim(false)}
            onToggleTerminal={() => setShowAwxSim(false)}
            {...simChromeProps}
          />
        </div>
      )}

      {isBaremetalGuiLab && !isSimPrimaryLab && showBaremetalSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel Sim={LazyBaremetalSimulator} label="bare metal" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowBaremetalSim(false)}
            onToggleTerminal={() => setShowBaremetalSim(false)} {...simChromeProps} />
        </div>
      )}
      {showHostedBaremetalLink && showBaremetalSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel Sim={LazyBaremetalSimulator} label="bare metal" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowBaremetalSim(false)}
            onToggleTerminal={() => setShowBaremetalSim(false)} {...simChromeProps} />
        </div>
      )}
      {showLxdLink && showLxdSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel Sim={LazyLxdConsole} label="LXD" sessionId={sessionId} scenario={scenario} embedded={false}
            onExit={() => setShowLxdSim(false)}
            onToggleTerminal={() => setShowLxdSim(false)} {...simChromeProps} />
        </div>
      )}
      {showVyosLink && showVyosSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyVyosConsole}
            label="VyOS"
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowVyosSim(false)}
            onToggleTerminal={() => {
              setShowVyosSim(false)
              setSimTerminalOpen(true)
            }}
            simTerminalOpen={simTerminalOpen}
            {...simChromeProps}
          />
        </div>
      )}
      {showDatacenterLink && showDatacenterSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyDatacenterSimulator}
            label="datacenter"
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowDatacenterSim(false)}
            onToggleTerminal={() => setShowDatacenterSim(false)}
            {...simChromeProps}
          />
        </div>
      )}

      {isTerraformSimLab && !isSimPrimaryLab && showTerraformSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyTerraformSimulator}
            name="terraform"
            label="Terraform"
            autoResetStorageOnError
            onResetStorage={() => { hardResetAwsSim(); resetTerraformAwsLabState() }}
            sessionId={sessionId}
            scenario={scenario}
            terminalSession={terminalSession}
            terminalHost={terminalHost}
            blockedCommands={blockedCmds}
            isMobile={isMobile}
            embedded={false}
            onExit={() => setShowTerraformSim(false)}
            onToggleTerminal={() => setShowTerraformSim(false)}
            {...simChromeProps}
          />
        </div>
      )}

      {showPackerLink && showPackerSim && (
        // Was a bare <Suspense>: a throw inside the Packer IDE escaped to the
        // route boundary and blanked the whole lab, terminal included. Every
        // other companion goes through LazySimPanel, which adds SimErrorBoundary
        // so a crash is contained to this overlay and offers a retry.
        // NOTE: do not pass `embedded` — PackerWorkspaceIde has no such prop and
        // showLabControls is what renders Hints/Check/+30m/Stop here.
        <LazySimPanel
          Sim={LazyPackerWorkspaceIde}
          name="packer"
          label="Packer workspace"
          sessionId={sessionId}
          scenario={scenario}
          terminalSession={terminalSession}
          terminalHost={terminalHost}
          blockedCommands={blockedCmds}
          isMobile={isMobile}
          onExit={() => setShowPackerSim(false)}
          {...simChromeProps}
          showLabControls
        />
      )}

      {/* Single AWS companion mount — terraform labs already set showHostedAwsLink. */}
      {(showHostedAwsLink || isTerraformSimLab) && showAwsSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyAwsLabOverlay}
            name="aws"
            label="AWS Console"
            autoResetStorageOnError
            resetStorageKey={awsSimStorageKey(useAuthStore.getState().user?.id)}
            onResetStorage={() => hardResetAwsSim()}
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowAwsSim(false)}
            onToggleTerminal={() => setShowAwsSim(false)}
            vmwareHref={showSimVmwareLink ? vmwareServerHref : null}
            {...simChromeProps}
          />
        </div>
      )}

      {(isTerraformSimLab || showHostedAzureLink) && showAzureSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyAzureConsole}
            label="Azure Portal"
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowAzureSim(false)}
            onToggleTerminal={() => setShowAzureSim(false)}
            {...simChromeProps}
          />
        </div>
      )}

      {(isTerraformSimLab || showHostedGcpLink) && showGcpSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyGcpConsole}
            label="GCP Console"
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowGcpSim(false)}
            onToggleTerminal={() => setShowGcpSim(false)}
            {...simChromeProps}
          />
        </div>
      )}

      {isDevOpsPipelineLab && !isSimPrimaryLab && showCicdSim && (
        <div className={companionOverlayClass}>
          <LazySimPanel
            Sim={LazyCicdPipelineSim}
            label="CI/CD pipeline"
            sessionId={sessionId}
            scenario={scenario}
            embedded={false}
            onExit={() => setShowCicdSim(false)}
            onToggleTerminal={() => setShowCicdSim(false)}
            vmwareHref={showSimVmwareLink ? vmwareServerHref : null}
            {...simChromeProps}
          />
        </div>
      )}

      {hasTicketConsoles && (
        <CrossTechConsoles
          consoles={ticketConsoles}
          active={crossConsole}
          onOpen={setCrossConsole}
          onClose={closeCrossConsole}
          sessionId={sessionId}
          scenario={scenario}
          overlayClassName={companionOverlayClass}
          chromeProps={simChromeProps}
          terminalProps={{ terminalSession, terminalHost, blockedCommands: blockedCmds, isMobile }}
        />
      )}

      {showFloatingCompanionStrip && (
        <CompanionToolStrip
          chips={floatingCompanionChips}
          activeKind={activeCompanionKind}
          onOpen={openCompanion}
        />
      )}

      {showShortcuts && (
        <div className="fixed inset-0 bg-black/70 z-50 flex items-center justify-center p-4" {...mouseOnly(() => setShowShortcuts(false))}>
          <div
            ref={shortcutsPanelRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-labelledby="lab-shortcuts-title"
            className="glass-card p-6 max-w-xs w-full outline-none"
            {...mouseOnly(e => e.stopPropagation())}
          >
            <h3 id="lab-shortcuts-title" className="text-base font-semibold text-white mb-4 flex items-center gap-2">
              <Keyboard size={16} className="text-accent-cyan" /> Keyboard Shortcuts
            </h3>
            <div className="space-y-2.5 text-sm">
              {[
                ['V', 'Validate / Check Solution'],
                ['H', 'Show / Hide Hints Panel'],
                ['F', 'Toggle Fullscreen Terminal'],
                ['R', 'Reset Timer Display'],
                ['?', 'Show / Hide This Overlay'],
                ['Ctrl + Enter', 'Check Solution (alt)'],
                ['Escape', 'Toggle Sidebar'],
              ].map(([key, action]) => (
                <div key={key} className="flex items-center justify-between gap-4">
                  <span className="text-surface-400 text-xs">{action}</span>
                  <kbd className="shrink-0 px-2 py-1 bg-surface-800 border border-surface-700 rounded text-xs text-surface-200 font-mono">{key}</kbd>
                </div>
              ))}
            </div>
            <button type="button" onClick={() => setShowShortcuts(false)} className="btn-secondary w-full mt-5 text-sm min-h-[44px]">Close</button>
          </div>
        </div>
      )}
    </div>
  )
}
