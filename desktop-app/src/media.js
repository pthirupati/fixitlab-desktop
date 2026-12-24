'use strict'
// macOS keeps its own camera and microphone switches. They are consulted only when the page
// asks for a device (the learner chose to enable it), never at launch.

const PRIVACY_PANES = {
  microphone: 'x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone',
  camera: 'x-apple.systempreferences:com.apple.preference.security?Privacy_Camera',
}

/** Resolves true when the system lets the app use every requested device. */
async function ensureMediaAccess(mediaTypes, { platform, systemPreferences, dialog, shell, win }) {
  if (platform !== 'darwin') return true
  const wanted = (mediaTypes || []).map((t) => (t === 'video' ? 'camera' : t === 'audio' ? 'microphone' : null)).filter(Boolean)
  for (const device of wanted) {
    let status = systemPreferences.getMediaAccessStatus(device)
    if (status === 'not-determined') status = (await systemPreferences.askForMediaAccess(device)) ? 'granted' : 'denied'
    if (status === 'granted') continue
    const { response } = await dialog.showMessageBox(win, {
      type: 'info', buttons: ['Open System Settings', 'Not now'], defaultId: 0, cancelId: 1,
      message: `FixItLab cannot use the ${device}.`,
      detail: `Turn it on in System Settings > Privacy & Security > ${device === 'camera' ? 'Camera' : 'Microphone'}, then try again.`,
    })
    if (response === 0) shell.openExternal(PRIVACY_PANES[device])
    return false
  }
  return true
}

module.exports = { ensureMediaAccess, PRIVACY_PANES }
