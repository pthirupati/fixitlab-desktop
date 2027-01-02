import { Outlet, Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuthStore } from '../../store/authStore'
import { useThemeStore } from '../../store/themeStore'
import {
  Home, LayoutDashboard, Target, Trophy, User, Menu, X, Bookmark, Layers, Sun, Moon, History, Award, Search, Mic2, FolderKanban, BookOpen,
  Terminal, Monitor, Wrench, PanelLeftClose, PanelLeftOpen, FileText, Ticket, Boxes, Route,
} from '../../ui/eagerIcons'
import { useState, useEffect, useRef } from 'react'
import api from '../../api/client'
import { FixitLogo } from '../design'
import { useModalA11y } from '../ConfirmModal'
import ConnectionBadge from '../../desktop/ConnectionBadge'
import AppActions from '../../desktop/shell/AppActions'
import { usePersistentState } from '../../hooks/usePersistentState'
import { useSearchExtras } from '../../desktop/searchExtras'
import { mouseOnly } from '../../utils/a11y'

const navItems = [
  { path: '/', icon: Home, label: 'Home' },
  { path: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
  { path: '/technologies', icon: Layers, label: 'Technologies' },
  { path: '/journeys', icon: Route, label: 'Learning Paths' },
  { path: '/scenarios', icon: Target, label: 'Scenarios' },
  { path: '/tutorials', icon: BookOpen, label: 'Tutorials' },
  { path: '/projects', icon: FolderKanban, label: 'Projects' },
  { path: '/workspaces', icon: FileText, label: 'Workspaces' },
  { path: '/playgrounds', icon: Terminal, label: 'Playgrounds' },
  { path: '/simulators', icon: Monitor, label: 'Lab consoles' },
  { path: '/certifications', icon: Award, label: 'Certifications' },
  { path: '/interviews', icon: Mic2, label: 'Interviews' },
  { path: '/achievements', icon: Trophy, label: 'Achievements' },
  { path: '/bookmarks', icon: Bookmark, label: 'Bookmarks' },
  { path: '/notes', icon: FileText, label: 'Notes' },
  { path: '/notifications', icon: History, label: 'Notifications' },
  { path: '/jira', icon: Ticket, label: 'Ticket Board' },
  { path: '/cmdb', icon: Boxes, label: 'Company CMDB' },
  { path: '/datacenter-estate', icon: Monitor, label: 'Datacenters' },
  { path: '/service-operations', icon: Wrench, label: 'Service Operations' },
  { path: '/lab-history', icon: History, label: 'History' },
  { path: '/profile', icon: User, label: 'Profile' },
  { path: '/desktop', icon: Wrench, label: 'Settings & Updates' },
]

const helpLinks = [
  { path: '/support', label: 'Support' },
  { path: '/faq', label: 'FAQ' },
  { path: '/about', label: 'About' },
  { path: '/terms', label: 'Terms' },
  { path: '/privacy', label: 'Privacy' },
]

// Pages that belong to a section without sitting under its address.
const SECTION_OF = { '/kubernetes': '/technologies' }

/** The one current section: the longest entry the address sits under. */
function activeNavPath(items, address) {
  const pathname = SECTION_OF[address] || address
  return items
    .map((item) => item.path)
    .filter((path) => path === pathname || (path !== '/' && path !== '/dashboard' && pathname.startsWith(`${path}/`)))
    .sort((a, b) => b.length - a.length)[0]
}

function SidebarContent({ navVisible, location, user, theme, toggleTheme, onNavClick, collapsed = false, onToggleCollapsed }) {
  const current = activeNavPath(navVisible, location.pathname)
  return (
    <>
      <div className={`shrink-0 pt-[18px] pb-4 flex items-center gap-2 ${collapsed ? 'flex-col px-2' : 'justify-between px-3.5'}`}>
        <FixitLogo to="/" size="md" showText={!collapsed} />
        {onToggleCollapsed && (
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-expanded={!collapsed}
            aria-keyshortcuts="Meta+B Control+B"
            aria-label={collapsed ? 'Show sidebar' : 'Hide sidebar'}
            title={`${collapsed ? 'Show' : 'Hide'} sidebar (⌘B / Ctrl+B)`}
            className="p-2 min-h-[36px] min-w-[36px] inline-flex items-center justify-center rounded-lg sidebar-nav-idle shrink-0"
          >
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
        )}
      </div>

      <nav className="flex-1 min-h-0 overflow-y-auto px-2.5 space-y-0.5" aria-label="Main navigation">
        {navVisible.map(({ path, icon: Icon, label }) => {
          const active = path === current
          return (
            <Link
              key={path}
              to={path}
              onClick={onNavClick}
              aria-current={active ? 'page' : undefined}
              aria-label={collapsed ? label : undefined}
              title={collapsed ? label : undefined}
              className={`sidebar-nav-link ${collapsed ? 'justify-center' : ''} ${active ? 'sidebar-nav-active' : 'sidebar-nav-idle'}`}
            >
              <Icon size={18} aria-hidden="true" />
              {!collapsed && label}
            </Link>
          )
        })}

      </nav>

      <nav aria-label="Help and information" className={`shrink-0 flex flex-wrap gap-x-3 gap-y-1 px-4 py-3 border-t border-white/[0.07] ${collapsed ? 'justify-center !px-1' : ''}`}>
        {(collapsed ? [{ path: '/support', label: 'Help' }] : helpLinks).map(({ path, label }) => (
          <Link key={path} to={path} onClick={onNavClick} aria-current={location.pathname === path ? 'page' : undefined}
            className={`text-xs py-1 ${location.pathname === path ? 'text-accent-cyan' : 'text-surface-400 hover:text-white'}`}>
            {label}
          </Link>
        ))}
      </nav>

      <div className="shrink-0 p-2.5 border-t border-white/[0.07] min-[1100px]:hidden">
        <div className="flex items-center gap-2 px-2 py-2">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-accent-cyan to-accent-purple flex items-center justify-center text-xs font-bold text-white shrink-0">
            {user?.first_name?.[0]?.toUpperCase() || user?.username?.[0]?.toUpperCase() || 'U'}
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-surface-200 truncate">
              {user?.first_name ? `${user.first_name} ${user.last_name || ''}`.trim() : user?.username}
            </p>
            <p className="text-xs text-surface-500 truncate">On this computer</p>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            className="p-1.5 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-400 hover:text-accent-amber transition-colors rounded-lg hover:bg-surface-800 shrink-0"
            aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
          >
            {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </div>
    </>
  )
}

export default function MainLayout() {
  const { user } = useAuthStore()
  const { theme, toggleTheme } = useThemeStore()
  const location = useLocation()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)
  const mobileNavRef = useModalA11y(mobileOpen, () => setMobileOpen(false))
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState(null)
  const [searchOpen, setSearchOpen] = useState(false)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const extras = useSearchExtras(searchQuery)
  const searchRef = useRef(null)
  const searchInputRef = useRef(null)
  const shortcutsPanelRef = useModalA11y(showShortcuts, () => setShowShortcuts(false))
  const navVisible = navItems
  const [collapsed, setCollapsed] = usePersistentState('fixitlab_sidebar_collapsed', false)

  useEffect(() => {
    const onKey = (e) => {
      // Not while typing: Ctrl+B belongs to tmux in the lab terminals and to bold in editors.
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName) || e.target?.isContentEditable
      if (typing || !(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== 'b') return
      e.preventDefault()
      setCollapsed((v) => !v)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setCollapsed])

  const isLabRoute = location.pathname.startsWith('/lab/')
  const isInterviewRoute = /^\/interviews\/(room|round|async)\//.test(location.pathname)
  const isFullscreenRoute = isLabRoute || isInterviewRoute

  useEffect(() => {
    if (!searchQuery || searchQuery.length < 2) {
      setSearchResults(null)
      return undefined
    }
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.get(`/search/?q=${encodeURIComponent(searchQuery)}`, { signal: controller.signal })
        .then(res => setSearchResults(res.data))
        .catch((err) => {
          if (controller.signal.aborted || err?.code === 'ERR_CANCELED') return
          setSearchResults({ failed: true })
        })
    }, 300)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [searchQuery])

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (searchRef.current && !searchRef.current.contains(e.target)) {
        setSearchOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Global Cmd/Ctrl+K focuses search; `?` opens the app shortcut sheet (X7a).
  useEffect(() => {
    if (isFullscreenRoute) return undefined
    const onKey = (e) => {
      const tag = e.target?.tagName
      const typing = tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        if (typing && e.target === searchInputRef.current) return
        e.preventDefault()
        searchInputRef.current?.focus()
        setSearchOpen(true)
        return
      }

      if (e.key === '?' && !e.metaKey && !e.ctrlKey && !e.altKey && !typing) {
        e.preventDefault()
        setShowShortcuts((open) => !open)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isFullscreenRoute])

  return (
    <div className="h-screen flex overflow-hidden bg-surface-950 relative" style={{ paddingRight: 'var(--sidepanel-dock, 0px)' }}>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:top-2 focus:left-2 focus:px-4 focus:py-2 focus:rounded-md focus:bg-accent-cyan focus:text-surface-950 focus:font-semibold"
      >
        Skip to main content
      </a>
      <AppActions />
      {/* Subtle ambient glow — reference dashboard uses flat dark, not heavy particles */}
      <div className="fixed inset-0 pointer-events-none overflow-hidden z-0">
        <div className="absolute inset-0 bg-surface-950" />
        <div className="absolute top-0 left-1/4 w-[480px] h-[480px] rounded-full bg-accent-cyan/[0.04] blur-[120px]" />
        <div className="absolute bottom-0 right-1/4 w-[400px] h-[400px] rounded-full bg-accent-purple/[0.05] blur-[100px]" />
      </div>

      {/* Desktop sidebar — fixed height, nav scrolls internally */}
      <aside aria-label="Sidebar" className={`hidden min-[1100px]:flex min-[1100px]:flex-col ${collapsed ? 'w-[68px]' : 'w-[248px]'} shrink-0 h-screen fx-sidebar z-30 transition-[width] duration-150`}>
        <SidebarContent
          navVisible={navVisible}
          location={location}
          user={user}
          theme={theme}
          toggleTheme={toggleTheme}
          onNavClick={() => {}}
          collapsed={collapsed}
          onToggleCollapsed={() => setCollapsed((v) => !v)}
        />
      </aside>

      {/* Mobile sidebar overlay */}
      <aside
        ref={mobileNavRef}
        tabIndex={mobileOpen ? -1 : undefined}
        role={mobileOpen ? 'dialog' : undefined}
        aria-modal={mobileOpen ? 'true' : undefined}
        aria-label={mobileOpen ? 'Main navigation' : undefined}
        aria-hidden={!mobileOpen}
        inert={mobileOpen ? undefined : ''}
        className={`
        min-[1100px]:hidden fixed inset-y-0 left-0 z-50 w-[248px] flex flex-col h-screen fx-sidebar outline-none
        transform transition-transform duration-300
        ${mobileOpen ? 'translate-x-0' : '-translate-x-full'}
      `}
      >
        <SidebarContent
          navVisible={navVisible}
          location={location}
          user={user}
          theme={theme}
          toggleTheme={toggleTheme}
          onNavClick={() => setMobileOpen(false)}
        />
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 bg-black/50 z-40 min-[1100px]:hidden" {...mouseOnly(() => setMobileOpen(false))} />
      )}

      {/* Main column — only this area scrolls */}
      {/* Lab and interview screens put fixed layers inside this column; it must stack above the z-30 sidebar. */}
      <div className={`flex-1 flex flex-col min-w-0 min-h-0 relative ${isFullscreenRoute ? 'z-[35]' : 'z-10'}`}>
        {/* Labs and interview rooms need the height: no empty bar once the sidebar is visible. */}
        <header className={`sticky top-0 shrink-0 z-40 fx-topbar ${isFullscreenRoute ? '!min-h-0 min-[1100px]:hidden' : ''}`}>
          {/* Mobile toggle + banners */}
          {/* Under 1100px the menu button, logo and search share one row. */}
          <div className="flex items-center">
              <div className={`min-[1100px]:hidden shrink-0 flex items-center gap-2 sm:gap-3 pl-2 sm:pl-4 ${isFullscreenRoute ? 'py-0.5' : ''}`}>
                <button type="button" onClick={() => setMobileOpen(!mobileOpen)} className="p-2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-400" aria-label={mobileOpen ? 'Close menu' : 'Open menu'}>
                  {mobileOpen ? <X size={20} /> : <Menu size={20} />}
                </button>
                <FixitLogo to="/" size="sm" />
              </div>

          {!isFullscreenRoute && (
            <div className="flex-1 min-w-0 flex items-center gap-4 px-4 sm:px-7 h-[62px]" ref={searchRef}>
              <div className="relative flex-1 max-w-[380px]">
                <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-white/40 pointer-events-none" />
                <input
                  ref={searchInputRef}
                  type="text"
                  placeholder="Search labs, tutorials, projects (⌘K)"
                  aria-label="Search labs, tutorials and projects"
                  value={searchQuery}
                  onChange={(e) => { setSearchQuery(e.target.value); setSearchOpen(true) }}
                  onFocus={() => setSearchOpen(true)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') { setSearchOpen(false); return }
                    if (e.key !== 'Enter' || !searchQuery.trim()) return
                    setSearchOpen(false); setSearchQuery('')
                    e.currentTarget.blur()
                    navigate(`/scenarios?search=${encodeURIComponent(searchQuery.trim())}`)
                  }}
                  aria-keyshortcuts="Meta+K Control+K"
                  className="fx-input"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => { setSearchQuery(''); setSearchResults(null); setSearchOpen(false) }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-500 hover:text-surface-300"
                    aria-label="Clear search"
                    title="Clear search"
                  >
                    <X size={14} />
                  </button>
                )}
                {searchOpen && searchResults && (
                  <div className="absolute top-full left-0 mt-2 w-full bg-surface-900 border border-white/10 rounded-xl shadow-2xl z-50 overflow-hidden max-h-80 overflow-y-auto">
                    {!searchResults.failed && (searchResults.results?.length > 0) && (
                      <Link
                        to={`/scenarios?search=${encodeURIComponent(searchQuery.trim())}`}
                        onClick={() => { setSearchOpen(false); setSearchQuery('') }}
                        className="block px-4 py-2.5 text-xs font-semibold text-accent-cyan border-b border-surface-800 hover:bg-surface-800/50"
                      >
                        See every matching lab (Enter)
                      </Link>
                    )}
                    {extras.map((item) => (
                      <Link key={item.to} to={item.to} onClick={() => { setSearchOpen(false); setSearchQuery('') }}
                        className="flex items-center gap-3 px-4 py-3 hover:bg-surface-800/50 border-b border-surface-800/50 last:border-0">
                        <BookOpen size={16} className="text-accent-purple shrink-0" />
                        <div className="min-w-0">
                          <p className="text-sm text-white truncate">{item.title}</p>
                          <p className="text-xs text-surface-500">{item.kind}</p>
                        </div>
                      </Link>
                    ))}
                    {searchResults.tutorials?.map((t) => (
                      <Link key={t.slug} to={`/tutorials/${t.slug}`} onClick={() => { setSearchOpen(false); setSearchQuery('') }}
                        className="flex items-center gap-3 px-4 py-3 hover:bg-surface-800/50 border-b border-surface-800/50 last:border-0">
                        <BookOpen size={16} className="text-accent-purple shrink-0" />
                        <div className="min-w-0">
                          <p className="text-sm text-white truncate">{t.title}</p>
                          <p className="text-xs text-surface-500">{['Tutorial', t.course].filter(Boolean).join(' · ')}</p>
                        </div>
                      </Link>
                    ))}
                    {(searchResults.scenarios?.length > 0 || searchResults.results?.length > 0) ? (
                      (searchResults.scenarios || searchResults.results || []).map((item, i) => (
                        <Link
                          key={i}
                          to={item.slug ? `/scenarios/${item.slug}` : '#'}
                          onClick={() => { setSearchOpen(false); setSearchQuery('') }}
                          className="flex items-center gap-3 px-4 py-3 hover:bg-surface-800/50 border-b border-surface-800/50 last:border-0"
                        >
                          <Target size={16} className="text-accent-cyan shrink-0" />
                          <div className="min-w-0">
                            <p className="text-sm text-white truncate">{item.title}</p>
                            <p className="text-xs text-surface-500">{[item.difficulty, item.category || item.technology].filter(Boolean).join(' · ')}</p>
                          </div>
                        </Link>
                      ))
                    ) : (searchResults.failed || (extras.length === 0 && !searchResults.tutorials?.length)) && (
                      <p role="status" className="px-4 py-6 text-sm text-surface-400 text-center">
                        {searchResults.failed ? 'Search is unavailable right now. Try again.' : <>No results for &ldquo;{searchQuery}&rdquo;</>}
                      </p>
                    )}
                  </div>
                )}
              </div>

              <div className="flex-1 hidden sm:block" />

              <div className="hidden min-[1100px]:flex items-center gap-2.5 shrink-0">
                <button
                  type="button"
                  onClick={() => setShowShortcuts(true)}
                  className="w-10 h-10 rounded-[11px] flex items-center justify-center bg-white/[0.04] border border-white/10 text-white/70 hover:bg-white/[0.09] transition-colors text-sm font-semibold"
                  aria-label="Keyboard shortcuts"
                  title="Keyboard shortcuts (?)"
                >
                  ?
                </button>
                <ConnectionBadge />
                <button
                  type="button"
                  onClick={toggleTheme}
                  className="w-10 h-10 rounded-[11px] flex items-center justify-center bg-white/[0.04] border border-white/10 text-white/70 hover:bg-white/[0.09] transition-colors"
                  aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
                >
                  {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
                </button>
                <Link
                  to="/profile"
                  className="flex items-center gap-2.5 pl-1.5 pr-3 py-1 rounded-xl bg-white/[0.04] border border-white/10 hover:bg-white/[0.07] transition-colors"
                >
                  <span className="w-[30px] h-[30px] rounded-lg flex items-center justify-center text-[13px] font-bold text-white bg-gradient-to-br from-accent-cyan to-accent-purple">
                    {user?.first_name?.[0]?.toUpperCase() || user?.username?.[0]?.toUpperCase() || 'U'}
                  </span>
                  <div className="leading-tight hidden xl:block">
                    <p className="text-[13px] font-semibold text-white m-0 truncate max-w-[120px]">
                      {user?.first_name ? `${user.first_name}${user.last_name ? ` ${user.last_name[0]}.` : ''}` : user?.username}
                    </p>
                    <p className="text-[11px] text-white/45 m-0">This computer</p>
                  </div>
                </Link>
              </div>
            </div>
          )}
          </div>
        </header>

        <main id="main-content" className={`flex-1 min-h-0 overflow-y-auto overflow-x-hidden ${isFullscreenRoute ? 'p-0' : 'p-3 sm:p-6 min-[1100px]:p-8'}`} role="main">
          <div className={isFullscreenRoute ? 'h-full min-h-0' : 'max-w-[1480px] w-full mx-auto'}>
            <Outlet />
          </div>
        </main>
      </div>

      {showShortcuts && (
        <div
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 p-4"
          {...mouseOnly(() => setShowShortcuts(false))}
          role="presentation"
        >
          <div
            ref={shortcutsPanelRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="app-shortcuts-title"
            className="w-full max-w-md rounded-xl border border-white/10 bg-surface-900 p-5 shadow-2xl"
            {...mouseOnly((e) => e.stopPropagation())}
          >
            <div className="flex items-start justify-between gap-3 mb-4">
              <h2 id="app-shortcuts-title" className="text-base font-semibold text-white m-0">
                Keyboard shortcuts
              </h2>
              <button
                type="button"
                onClick={() => setShowShortcuts(false)}
                className="min-h-[44px] min-w-[44px] inline-flex items-center justify-center text-surface-400 hover:text-white"
                aria-label="Close shortcuts"
              >
                <X size={18} />
              </button>
            </div>
            <ul className="space-y-2.5 text-sm text-surface-300 m-0 p-0 list-none">
              {[
                ['⌘ / Ctrl + K', 'Focus global search'],
                ['⌘ / Ctrl + Shift + P', 'Command palette: go to any page or lab'],
                ['⌘ / Ctrl + F', 'Find on this page'],
                ['Alt + ← / →, or ⌘ [ / ]', 'Back and forward'],
                ['⌘ / Ctrl + plus, minus, 0', 'Zoom (remembered)'],
                ['⌘ / Ctrl + B', 'Hide or show the sidebar'],
                ['?', 'Toggle this shortcut sheet'],
                ['Esc', 'Close dialogs and menus'],
              ].map(([keys, desc]) => (
                <li key={keys} className="flex items-center justify-between gap-4">
                  <span>{desc}</span>
                  <kbd className="shrink-0 rounded-md border border-white/10 bg-white/[0.04] px-2 py-1 text-[11px] font-medium text-white/80">
                    {keys}
                  </kbd>
                </li>
              ))}
            </ul>
            <p className="mt-4 mb-0 text-xs text-surface-500">
              Inside a lab, press <kbd className="px-1 rounded border border-white/10">?</kbd> for
              lab-specific bindings. AWS and datacenter consoles have their own sheets.
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
