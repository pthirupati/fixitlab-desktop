import { Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { Suspense } from 'react'
import { lazyWithRetry } from '../utils/lazyWithRetry'
import ErrorBoundary from '../components/ErrorBoundary'
import RuntimeBadge from '../desktop/RuntimeBadge'
import ShiftPager from '../pages/retention/ShiftPager'
const RealLinux = lazyWithRetry(() => import('../desktop/pages/RealLinux'))
const Workspaces = lazyWithRetry(() => import('../desktop/pages/Workspaces'))

// Layout (always loaded)
import MainLayout from '../components/layout/MainLayout'

// Lazy-loaded pages (code-split)
const Home = lazyWithRetry(() => import('../pages/Home'))
const Dashboard = lazyWithRetry(() => import('../pages/Dashboard'))
const Technologies = lazyWithRetry(() => import('../pages/Technologies'))
const TechnologyDetail = lazyWithRetry(() => import('../pages/TechnologyDetail'))
const Scenarios = lazyWithRetry(() => import('../pages/Scenarios'))
const ScenarioDetail = lazyWithRetry(() => import('../pages/ScenarioDetail'))
const LabRunner = lazyWithRetry(() => import('../pages/LabRunner'))
const JiraTicketPage = lazyWithRetry(() => import('../pages/JiraTicketPage'))
const JiraBoard = lazyWithRetry(() => import('../pages/JiraBoard'))
const CompanyCmdb = lazyWithRetry(() => import('../pages/CompanyCmdb'))
const ServiceOperations = lazyWithRetry(() => import('../pages/ServiceOperations'))
const DatacenterEstate = lazyWithRetry(() => import('../pages/DatacenterEstate'))
const Profile = lazyWithRetry(() => import('../pages/Profile'))
const Bookmarks = lazyWithRetry(() => import('../pages/Bookmarks'))
const Notes = lazyWithRetry(() => import('../pages/notes/Notes'))
const Notifications = lazyWithRetry(() => import('../pages/notes/Notifications'))
const LabHistory = lazyWithRetry(() => import('../pages/LabHistory'))
const Achievements = lazyWithRetry(() => import('../pages/Achievements'))
const SessionReplay = lazyWithRetry(() => import('../pages/SessionReplay'))
const Skills = lazyWithRetry(() => import('../pages/retention/Skills'))
const Review = lazyWithRetry(() => import('../pages/retention/Review'))
const Handled = lazyWithRetry(() => import('../pages/retention/Handled'))
const Drills = lazyWithRetry(() => import('../pages/drills/Drills'))
const Shift = lazyWithRetry(() => import('../pages/retention/Shift'))
const NotFound = lazyWithRetry(() => import('../pages/NotFound'))
const InterviewHub = lazyWithRetry(() => import('../pages/interviews/InterviewHub'))
const InterviewSetup = lazyWithRetry(() => import('../pages/interviews/InterviewSetup'))
const InterviewCampaign = lazyWithRetry(() => import('../pages/interviews/InterviewCampaign'))
const InterviewRoom = lazyWithRetry(() => import('../pages/interviews/InterviewRoom'))
const InterviewReport = lazyWithRetry(() => import('../pages/interviews/InterviewReport'))
const VMwareSimulator = lazyWithRetry(() => import('../pages/vmware/VMwareSimulator'))
const Tutorials = lazyWithRetry(() => import('../pages/tutorials/Tutorials'))
const TutorialDetail = lazyWithRetry(() => import('../pages/tutorials/TutorialDetail'))
const Lessons = lazyWithRetry(() => import('../pages/tutorials/Lessons'))
const LessonPlayer = lazyWithRetry(() => import('../pages/tutorials/LessonPlayer'))
const Certifications = lazyWithRetry(() => import('../pages/certifications/Certifications'))
const CertificationDetail = lazyWithRetry(() => import('../pages/certifications/CertificationDetail'))
const KubernetesWorkspace = lazyWithRetry(() => import('../pages/KubernetesWorkspace'))
const Playgrounds = lazyWithRetry(() => import('../pages/playgrounds/Playgrounds'))
const PlaygroundDetail = lazyWithRetry(() => import('../pages/playgrounds/PlaygroundDetail'))
const Journeys = lazyWithRetry(() => import('../pages/journeys/Journeys'))
const JourneyDetail = lazyWithRetry(() => import('../pages/journeys/JourneyDetail'))
const Projects = lazyWithRetry(() => import('../pages/projects/Projects'))
const ProjectDetail = lazyWithRetry(() => import('../pages/projects/ProjectDetail'))
const CertificateView = lazyWithRetry(() => import('../pages/CertificateView'))
const SimulatorLauncher = lazyWithRetry(() => import('../pages/SimulatorLauncher'))
const DesktopSettings = lazyWithRetry(() => import('../desktop/DesktopSettings'))
const TeamChat = lazyWithRetry(() => import('../pages/TeamChat'))
const QuestionBank = lazyWithRetry(() => import('../desktop/pages/QuestionBank'))
const About = lazyWithRetry(() => import('../desktop/pages/About'))
const Support = lazyWithRetry(() => import('../desktop/pages/Support'))
const Faq = lazyWithRetry(() => import('../desktop/pages/Faq'))
const Terms = lazyWithRetry(() => import('../desktop/pages/Terms'))
const Privacy = lazyWithRetry(() => import('../desktop/pages/Privacy'))

// This is the desktop app: there is no sign-in, billing, admin, team, marketing or
// recruiter surface. Any stale link, bookmark or persisted route that still points at
// one lands on the dashboard instead of a 404.
const HIDDEN_PREFIXES = ['/login', '/register', '/forgot-password', '/reset-password', '/pricing',
  '/payment', '/subscriptions', '/contact-sales', '/team', '/admin',
  '/blog', '/refunds', '/unsubscribe', '/contact', '/verify-certificate', '/acceptable-use', '/changelog',
  '/mock-interviews', '/interviews/invite', '/interviews/compare', '/interviews/async',
  '/interviews/analytics', '/interviews/templates',
  '/community', '/leaderboard', '/auth']
export function isDesktopHiddenPath(pathname) {
  return HIDDEN_PREFIXES.some((p) => pathname === p || pathname.startsWith(p + '/'))
}

function PageLoader() {
  return (
    <div className="flex items-center justify-center min-h-[60vh]">
      <div className="flex flex-col items-center gap-3">
        <div className="w-8 h-8 border-2 border-accent-cyan/30 border-t-accent-cyan rounded-full animate-spin" />
        <span className="text-sm text-surface-400">Loading...</span>
      </div>
    </div>
  )
}

/** The full-screen console, labelled with where it runs. */
function VMwareConsole() {
  return (
    <>
      {/* This screen has no app shell, so the shift pager gets its strip here. */}
      <div className="flex flex-col h-screen [&>.vmware-sim]:flex-1 [&>.vmware-sim]:min-h-0">
        <ShiftPager />
        <VMwareSimulator />
      </div>
      <RuntimeBadge className="fixed bottom-1 left-1 z-[95] pointer-events-none" />
    </>
  )
}

export default function AppRouter() {
  // Route-level error boundary keyed by pathname: a crash on one page shows the
  // recovery UI for THAT page, and navigating elsewhere remounts a fresh boundary.
  const location = useLocation()
  if (isDesktopHiddenPath(location.pathname)) return <Navigate to="/dashboard" replace />
  return (
    <ErrorBoundary key={location.pathname}>
    <Suspense fallback={<PageLoader />}>
      <Routes>
        {/* Vmware simulator: both URL forms have live producers (LabJourneyStrip,
            TerraformWorkspaceIde, and the pure-VMware redirect in LabRunner). */}
        <Route path="/vmware/:sessionId" element={<VMwareConsole />} />
        <Route path="/vmware-sim" element={<VMwareConsole />} />

        {/* The AWS console only exists embedded (AwsLabOverlay's own MemoryRouter). */}
        <Route element={<MainLayout />}>
          <Route path="/" element={<Home />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/technologies" element={<Technologies />} />
          <Route path="/technologies/:slug" element={<TechnologyDetail />} />
          <Route path="/simulators" element={<SimulatorLauncher />} />
          <Route path="/scenarios" element={<Scenarios />} />
          <Route path="/scenarios/:slug" element={<ScenarioDetail />} />
          <Route path="/lab/:sessionId" element={<LabRunner />} />
          <Route path="/jira" element={<JiraBoard />} />
          <Route path="/cmdb" element={<CompanyCmdb />} />
          <Route path="/service-operations" element={<ServiceOperations />} />
          <Route path="/datacenter-estate" element={<DatacenterEstate />} />
          <Route path="/team-chat" element={<TeamChat />} />
          <Route path="/jira/:issueKey" element={<JiraTicketPage />} />
          <Route path="/tutorials" element={<Tutorials />} />
          <Route path="/tutorials/learn" element={<Lessons />} />
          <Route path="/tutorials/learn/:slug" element={<LessonPlayer />} />
          <Route path="/tutorials/:slug" element={<TutorialDetail />} />
          <Route path="/certifications" element={<Certifications />} />
          <Route path="/question-bank" element={<QuestionBank />} />
          <Route path="/certifications/:slug" element={<CertificationDetail />} />
          <Route path="/kubernetes" element={<KubernetesWorkspace />} />
          <Route path="/playgrounds" element={<Playgrounds />} />
          <Route path="/playgrounds/:slug" element={<PlaygroundDetail />} />
          <Route path="/journeys" element={<Journeys />} />
          <Route path="/journeys/:slug" element={<JourneyDetail />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/projects/:slug" element={<ProjectDetail />} />
          <Route path="/bookmarks" element={<Bookmarks />} />
          <Route path="/notes" element={<Notes />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/lab-history" element={<LabHistory />} />
          <Route path="/skills" element={<Skills />} />
          <Route path="/review/:sessionId" element={<Review />} />
          <Route path="/handled" element={<Handled />} />
          <Route path="/drills" element={<Drills />} />
          <Route path="/shift" element={<Shift />} />
          <Route path="/achievements" element={<Achievements />} />
          <Route path="/certificate/:kind/:id" element={<CertificateView />} />
          <Route path="/session-replay/:sessionId" element={<SessionReplay />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/desktop" element={<DesktopSettings />} />
          <Route path="/workspaces" element={<Workspaces />} />
          <Route path="/real-linux" element={<RealLinux />} />
          <Route path="/about" element={<About />} />
          <Route path="/support" element={<Support />} />
          <Route path="/faq" element={<Faq />} />
          <Route path="/terms" element={<Terms />} />
          <Route path="/privacy" element={<Privacy />} />
          <Route path="/interviews" element={<InterviewHub />} />
          <Route path="/interviews/setup" element={<InterviewSetup />} />
          <Route path="/interviews/campaign/:campaignId" element={<InterviewCampaign />} />
          <Route path="/interviews/room/:roundId" element={<InterviewRoom />} />
          <Route path="/interviews/round/:roundId" element={<InterviewRoom />} />
          <Route path="/interviews/round/:roundId/report" element={<InterviewReport />} />
        </Route>

        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
    </ErrorBoundary>
  )
}
