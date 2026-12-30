'use strict'
// The screen shown when the engine cannot open the database. Nothing here removes data:
// the engine keeps the file it replaces in the backups folder.

const day = (iso) => new Date(iso).toLocaleString()

/** info: { reason: 'damaged'|'failed', message, copies: [{ name, created }] } */
function recoveryDialog(info = {}) {
  const damaged = info.reason === 'damaged'
  const copy = info.copies?.[0]
  const offered = [
    copy && ['Restore last copy', `restore:${copy.name}`],
    [damaged ? 'Open anyway' : 'Try again', damaged ? 'ignore' : 'retry'],
    ['Start fresh', 'reset'],
    ['Open data folder', 'folder'],
    ['Quit', null],
  ].filter(Boolean)
  const detail = [
    info.message,
    copy ? `The last copy of your data was made ${day(copy.created)}. Work done after that is not in it.` : 'No usable copy of your data was found.',
    'Whatever you choose, the current file is kept in the data folder under backups. Backup files can be restored from Settings.',
  ].filter(Boolean).join('\n\n')
  return {
    choices: offered.map((o) => o[1]),
    options: {
      type: 'error',
      buttons: offered.map((o) => o[0]),
      defaultId: 0,
      cancelId: offered.length - 1,
      message: damaged ? 'Your FixItLab database is damaged.' : 'FixItLab could not prepare your data.',
      detail,
    },
  }
}

const confirmReset = () => ({
  type: 'warning',
  buttons: ['Cancel', 'Start fresh'],
  defaultId: 0,
  cancelId: 0,
  message: 'Start with an empty FixItLab?',
  detail: 'Your progress will not be shown until you restore a backup. The old file is kept in the data folder under backups.',
})

module.exports = { recoveryDialog, confirmReset }
