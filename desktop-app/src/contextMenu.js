'use strict'
// Pure template builder so the right-click menu is unit-testable without launching Electron.

/** The menu for one right click, from Electron's `context-menu` params; empty when there is nothing to offer. */
function contextMenuTemplate({ isEditable = false, selectionText = '', editFlags = {} } = {}) {
  const selected = selectionText.trim() !== ''
  if (isEditable) {
    return [
      { role: 'cut', enabled: !!editFlags.canCut },
      { role: 'copy', enabled: !!editFlags.canCopy },
      { role: 'paste', enabled: !!editFlags.canPaste },
      { type: 'separator' },
      { role: 'selectAll', enabled: editFlags.canSelectAll !== false },
    ]
  }
  return selected ? [{ role: 'copy' }, { type: 'separator' }, { role: 'selectAll' }] : []
}

module.exports = { contextMenuTemplate }
