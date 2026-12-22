'use strict'
// Ad-hoc sign the whole macOS app after electron-builder has packed it.
//
// Why: we have no paid Developer ID. electron-builder (identity: null) leaves Electron's original
// linker-signed stub on the main binary while it edits Info.plist and adds resources, so the
// bundle's signature is *invalid*. On Apple Silicon a quarantined (downloaded) app with an
// invalid signature is reported as "FixItLab is damaged and can't be opened. Move it to the Bin".
// A valid ad-hoc signature turns that into the normal "unidentified developer" prompt that
// System Settings > Privacy & Security > Open Anyway (or right-click > Open) clears.
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name)
    if (e.isSymbolicLink()) continue
    if (e.isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

function isMachO(file) {
  try {
    const fd = fs.openSync(file, 'r'); const b = Buffer.alloc(4); fs.readSync(fd, b, 0, 4, 0); fs.closeSync(fd)
    const m = b.readUInt32BE(0)
    return [0xfeedface, 0xfeedfacf, 0xcefaedfe, 0xcffaedfe, 0xcafebabe, 0xbebafeca].includes(m)
  } catch { return false }
}

exports.default = async function afterSign(context) {
  if (context.electronPlatformName !== 'darwin') return
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`)
  const sign = (target, extra = []) =>
    execFileSync('codesign', ['--force', '--sign', '-', '--timestamp=none', ...extra, target], { stdio: 'pipe' })

  // 1. every loose Mach-O (the frozen Python engine, dylibs, .so files), deepest paths first
  const machos = walk(app).filter(isMachO).sort((a, b) => b.split('/').length - a.split('/').length)
  for (const f of machos) sign(f)
  // 2. nested bundles (Electron Framework, helpers), innermost first, then the app itself
  const bundles = walk(app).map((f) => f.split('.app/')[0] + '.app').filter((v, i, a) => a.indexOf(v) === i)
  void bundles
  for (const dir of ['Contents/Frameworks']) {
    const d = path.join(app, dir)
    if (!fs.existsSync(d)) continue
    for (const e of fs.readdirSync(d)) {
      const p = path.join(d, e)
      if (/\.(app|framework)$/.test(e)) sign(p, ['--deep'])
    }
  }
  sign(app, ['--deep'])
  execFileSync('codesign', ['--verify', '--deep', '--strict', app], { stdio: 'pipe' })
  console.log(`  • ad-hoc signed and verified ${app} (${machos.length} native files)`)
}
