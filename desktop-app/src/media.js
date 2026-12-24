'use strict'
// macOS keeps its own camera and microphone switches. They are consulted only when the page
// asks for a device (the learner chose to enable it), never at launch.
//
// The app is signed ad hoc, so every new build has a new code identity and macOS may go on
// refusing it while the old switch still shows as on. Resetting FixItLab's own entry makes
// the system forget it and ask again.

const { execFile } = require('node:child_process')

const BUNDLE_ID = 'in.fixitlab.desktop' // build.appId in package.json
const NAMES = { microphone: 'Microphone', camera: 'Camera' }

const PRIVACY_PANES = {
  microphone: 'x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone',
  camera: 'x-apple.systempreferences:com.apple.preference.security?Privacy_Camera',
}

/** Forget what the system decided about this app (only this app) for one device. */
function resetAccess(device) {
  return new Promise((resolve) => {
    execFile('/usr/bin/tccutil', ['reset', NAMES[device], BUNDLE_ID], (error) => resolve(!error))
  })
}

/** Resolves true when the system lets the app use every requested device. */
async function ensureMediaAccess(mediaTypes, { platform, systemPreferences, dialog, shell, win, reset = resetAccess }) {
  if (platform !== 'darwin') return true
  const wanted = (mediaTypes || []).map((t) => (t === 'video' ? 'camera' : t === 'audio' ? 'microphone' : null)).filter(Boolean)
  for (const device of wanted) {
    let status = systemPreferences.getMediaAccessStatus(device)
    if (status === 'not-determined') status = (await systemPreferences.askForMediaAccess(device)) ? 'granted' : 'denied'
    if (status === 'granted') continue
    if (status === 'restricted') {
      await dialog.showMessageBox(win, {
        type: 'info', buttons: ['OK'],
        message: `This Mac does not allow apps to use the ${device}.`,
        detail: 'It is restricted by Screen Time or by whoever manages this computer.',
      })
      return false
    }
    const { response } = await dialog.showMessageBox(win, {
      type: 'info', buttons: ['Open System Settings', 'Ask me again', 'Not now'], defaultId: 0, cancelId: 2,
      message: `FixItLab cannot use the ${device}.`,
      detail: `Turn it on in System Settings > Privacy & Security > ${NAMES[device]}, then try again.\n\n`
        + 'If FixItLab is already switched on there (common after installing a new version), choose "Ask me again".',
    })
    if (response === 0) shell.openExternal(PRIVACY_PANES[device])
    if (response !== 1) return false
    if (await reset(device) && await systemPreferences.askForMediaAccess(device)) continue
    await dialog.showMessageBox(win, {
      type: 'info', buttons: ['OK'],
      message: 'Quit FixItLab and open it again.',
      detail: `macOS will then ask for the ${device} the next time you turn it on.`,
    })
    return false
  }
  return true
}

module.exports = { ensureMediaAccess, resetAccess, PRIVACY_PANES, BUNDLE_ID }
