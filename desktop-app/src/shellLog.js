'use strict'
// The app window's own log, beside the engine's. Same line shape, so diagnostics reads both.
const fs = require('node:fs')
const path = require('node:path')

const MAX_BYTES = 1024 * 1024

const stamp = (d = new Date()) => d.toISOString().replace('T', ' ').replace('.', ',').slice(0, 23)

function createLog(dataDir) {
  const file = path.join(dataDir, 'logs', 'shell.log')
  return (level, message) => {
    try {
      fs.mkdirSync(path.dirname(file), { recursive: true })
      if (fs.existsSync(file) && fs.statSync(file).size > MAX_BYTES) fs.renameSync(file, `${file}.1`)
      // One record per line: diagnostics only ever quotes the first line of an error.
      fs.appendFileSync(file, `${stamp()} ${level} ${String(message).replace(/\r?\n/g, ' | ')}\n`)
    } catch { /* logging must never break the app */ }
  }
}

module.exports = { createLog, stamp }
