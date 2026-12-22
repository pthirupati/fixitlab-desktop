import { BrowserRouter } from 'react-router-dom'
import DismissableToaster from './components/DismissableToaster'
import { useEffect, useState } from 'react'
import ErrorBoundary from './components/ErrorBoundary'
import OfflineBanner from './components/OfflineBanner'
import ScrollToTop from './components/ScrollToTop'
import AppRouter from './router/AppRouter'
import ChangelogModal from './components/ChangelogModal'
import LegalReacceptanceModal from './components/LegalReacceptanceModal'
import useSessionTimeout from './hooks/useSessionTimeout'
import { useThemeStore } from './store/themeStore'
import { useAuthStore } from './store/authStore'
import { authApi } from './api/auth'
import { rehydrateAwsSimForUser, waitAwsPersistHydrated } from './utils/awsSimLifecycle'
import { IS_DESKTOP } from './desktop/env'
import DesktopBoot from './desktop/DesktopBoot'
import UpdateBanner from './desktop/UpdateBanner'
import { ensureDesktopSession } from './desktop/api'

function SessionMonitor() {
  useSessionTimeout()
  return null
}

function ThemeInit() {
  const initTheme = useThemeStore((s) => s.initTheme)
  useEffect(() => { initTheme() }, [])
  return null
}

/** Validate persisted auth against the server on boot; clear stale local state.
 * Gates children so LabRunner / AWS console never mount mid-rehydrate (race that
 * undoes AwsLabOverlay's clean-seed reset and can throw Lab environment error).
 */
function AuthBootValidator({ children }) {
  const [checked, setChecked] = useState(false)
  const logout = useAuthStore((s) => s.logout)
  const setAuth = useAuthStore((s) => s.setAuth)

  useEffect(() => {
    let cancelled = false
    // Desktop build: there is no login screen. (Re)establish the single local session.
    const establishLocalSession = async () => {
      await ensureDesktopSession()
      await rehydrateAwsSimForUser()
    }
    ;(async () => {
      try {
        if (useAuthStore.getState().isAuthenticated) {
          try {
            const profile = await authApi.getProfile()
            if (cancelled) return
            const { accessToken, refreshToken } = useAuthStore.getState()
            setAuth(profile, accessToken, refreshToken)
            await rehydrateAwsSimForUser()
          } catch {
            if (IS_DESKTOP) {
              try { await establishLocalSession() } catch { if (!cancelled) logout() }
            } else if (!cancelled) logout()
            await waitAwsPersistHydrated()
          }
        } else {
          if (IS_DESKTOP) {
            try { await establishLocalSession() } catch { /* backend not ready: DesktopBoot already waited */ }
          }
          await waitAwsPersistHydrated()
        }
      } finally {
        if (!cancelled) setChecked(true)
      }
    })()
    return () => { cancelled = true }
  }, [logout, setAuth])

  if (!checked) {
    return (
      <div className="flex items-center justify-center min-h-screen bg-surface-950">
        <div className="w-8 h-8 border-2 border-accent-cyan/30 border-t-accent-cyan rounded-full animate-spin" />
      </div>
    )
  }
  return children
}

function AppShell() {
  const app = (
    <AuthBootValidator>
      <ScrollToTop />
      <OfflineBanner />
      {!IS_DESKTOP && <SessionMonitor />}
      <DismissableToaster />
      {!IS_DESKTOP && <ChangelogModal />}
      {!IS_DESKTOP && <LegalReacceptanceModal />}
      <AppRouter />
      {IS_DESKTOP && <UpdateBanner />}
    </AuthBootValidator>
  )
  return (
    <BrowserRouter>
      <ThemeInit />
      {/* Desktop: wait for the local engine and run first-run setup before anything else.
          Inside the router because the wizard renders router links (logo). */}
      {IS_DESKTOP ? <DesktopBoot>{app}</DesktopBoot> : app}
    </BrowserRouter>
  )
}

export default function App() {
  return (
    <ErrorBoundary>
      <AppShell />
    </ErrorBoundary>
  )
}
