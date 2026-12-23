'use strict'
// Pure template builder so the menu is unit-testable without launching Electron.

/** go(path) shows a page of the app in the current window. */
function menuTemplate({ isMac, go }) {
  const help = [
    { label: 'Support', click: () => go('/support') },
    { label: 'FAQ', click: () => go('/faq') },
    { label: 'Check for Updates…', click: () => go('/desktop?check=1') },
    { type: 'separator' },
    { label: 'About FixItLab', click: () => go('/about') },
  ]
  return [
    ...(isMac ? [{ role: 'appMenu' }] : []),
    { role: 'editMenu' },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'togglefullscreen' }, { type: 'separator' },
      { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }] },
    { role: 'windowMenu' },
    { role: 'help', submenu: help },
  ]
}

/** Script that changes route inside the running page, without reloading it. */
function navigateScript(path) {
  return `window.history.pushState({}, '', ${JSON.stringify(path)}); window.dispatchEvent(new PopStateEvent('popstate'))`
}

module.exports = { menuTemplate, navigateScript }
