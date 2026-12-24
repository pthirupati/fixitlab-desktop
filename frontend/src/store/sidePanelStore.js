import { create } from 'zustand'

/**
 * Tools that belong next to the current page (Jira ticket, vCenter, session replay) open in an
 * in-app side panel. Opening them as new tabs spawned a second copy of the whole desktop app.
 */
export const useSidePanel = create((set) => ({
  panel: null,
  open: (panel) => set({ panel }),
  close: () => set({ panel: null }),
}))

export const openJiraPanel = (issueKey, sessionId = '') =>
  useSidePanel.getState().open({ type: 'jira', issueKey, sessionId: sessionId || '' })
export const openVmwarePanel = (sessionId, scenario = '') =>
  useSidePanel.getState().open({ type: 'vmware', sessionId, scenario: scenario || '' })
/** For the `/vmware/<session>?scenario=<slug>` links the lab consoles are given. */
export function openVmwarePanelFromHref(href) {
  const url = new URL(href, 'http://local')
  const sessionId = url.searchParams.get('session') || url.pathname.split('/')[2] || ''
  openVmwarePanel(sessionId, url.searchParams.get('scenario') || '')
}
export const openReplayPanel = (sessionId) => useSidePanel.getState().open({ type: 'replay', sessionId })

/** onClick for an <a href> that should open beside the page instead of navigating. */
export const inPanel = (open) => (e) => {
  e.preventDefault()
  open()
}
