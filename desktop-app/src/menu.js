'use strict'
// Pure template builder so the menu is unit-testable without launching Electron.

/** go(path) shows a page of the app; act(name) asks the page to do something. */
function menuTemplate({ isMac, go, act = () => {} }) {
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
    { label: 'Go', submenu: [
      { label: 'Back', click: () => act('back') },
      { label: 'Forward', click: () => act('forward') },
      { type: 'separator' },
      { label: 'Find on Page…', click: () => act('find') },
      { label: 'Command Palette…', click: () => act('palette') },
    ] },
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

/** Script that hands a menu choice or mouse button to the page. */
function actionScript(name) {
  return `window.dispatchEvent(new CustomEvent('fixitlab:action', { detail: ${JSON.stringify(name)} }))`
}

module.exports = { menuTemplate, navigateScript, actionScript }
