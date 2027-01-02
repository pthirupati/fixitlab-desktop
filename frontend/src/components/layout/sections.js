/**
 * The main menu. The side menu holds only these groups; the pages of a group are tabs across the top of each of
 * them. Technologies and their subjects are never listed in the side menu: they are a page under Learn.
 */
import { Building2, GraduationCap, Home, Mic2, Settings, Target, TrendingUp } from '../../ui/eagerIcons'

export const SECTIONS = [
  { key: 'home', label: 'Home', to: '/', icon: Home, pages: [] },
  {
    key: 'learn', label: 'Learn', to: '/journeys', icon: GraduationCap,
    pages: [{ path: '/journeys', label: 'Learning paths' }, { path: '/tutorials', label: 'Tutorials' }, { path: '/technologies', label: 'Technologies' },
      { path: '/certifications', label: 'Certifications' }, { path: '/question-bank', label: 'Question banks' }],
  },
  {
    key: 'practice', label: 'Practice', to: '/scenarios', icon: Target,
    pages: [{ path: '/scenarios', label: 'Labs' }, { path: '/drills', label: 'Command drills' }, { path: '/projects', label: 'Projects' }, { path: '/playgrounds', label: 'Playgrounds' },
      { path: '/simulators', label: 'Lab consoles' }, { path: '/kubernetes', label: 'Kubernetes cluster' }, { path: '/real-linux', label: 'Real Linux' },
      { path: '/workspaces', label: 'Workspaces' }],
  },
  {
    key: 'company', label: 'Company', to: '/jira', icon: Building2,
    pages: [{ path: '/jira', label: 'Tickets' }, { path: '/shift', label: 'Shift mode' }, { path: '/cmdb', label: 'CMDB' }, { path: '/datacenter-estate', label: 'Datacenters' },
      { path: '/service-operations', label: 'Service operations' }, { path: '/team-chat', label: 'Team chat' }],
  },
  { key: 'interview', label: 'Interview', to: '/interviews', icon: Mic2, pages: [] },
  {
    key: 'progress', label: 'Progress', to: '/dashboard', icon: TrendingUp,
    pages: [{ path: '/dashboard', label: 'Overview' }, { path: '/skills', label: 'Skill map' }, { path: '/handled', label: 'Incidents handled' },
      { path: '/achievements', label: 'Achievements' }, { path: '/lab-history', label: 'History' },
      { path: '/notes', label: 'Notes' }, { path: '/bookmarks', label: 'Bookmarks' }, { path: '/notifications', label: 'Notifications' }],
  },
  {
    key: 'settings', label: 'Settings', to: '/desktop', icon: Settings,
    pages: [{ path: '/desktop', label: 'Settings & Updates' }, { path: '/profile', label: 'Profile' }, { path: '/support', label: 'Support' }, { path: '/faq', label: 'FAQ' },
      { path: '/about', label: 'About' }, { path: '/terms', label: 'Terms' }, { path: '/privacy', label: 'Privacy' }],
  },
]

// Addresses that belong to a group without being one of its tabs or sitting under one.
const ALSO = { '/certificate': 'progress', '/session-replay': 'progress', '/review': 'progress' }

const under = (pathname, path) => pathname === path || (path !== '/' && pathname.startsWith(`${path}/`))

/** The group an address belongs to, and the tab in it: { section, page } (either may be undefined). */
export function locate(pathname) {
  let best
  for (const section of SECTIONS) {
    for (const { path } of section.pages.length ? section.pages : [{ path: section.to }]) {
      if (under(pathname, path) && (!best || path.length > best.page.length)) best = { section, page: path }
    }
  }
  if (best) return best
  const key = Object.entries(ALSO).find(([path]) => under(pathname, path))?.[1]
  return { section: SECTIONS.find((s) => s.key === key), page: undefined }
}
