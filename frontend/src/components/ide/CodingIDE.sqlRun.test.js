// @vitest-environment node
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

/**
 * SQL labs: Run executes the script on the server's SQLite (there is no SQLite in the browser runtime) and shows every
 * statement's output. It must never grade or complete a lab, and the desktop layout must not be covered by the small-screen sheet.
 */
const here = dirname(fileURLToPath(import.meta.url))
const SRC = readFileSync(join(here, 'CodingIDE.jsx'), 'utf8')
const CSS = readFileSync(join(here, '..', '..', 'styles', 'vscode-workbench.css'), 'utf8')
const API = readFileSync(join(here, '..', '..', 'api', 'labs.js'), 'utf8')

describe('SQL Run', () => {
  it('calls the server run endpoint for sql, from the Run handler only', () => {
    const run = SRC.slice(SRC.indexOf('const handleRun'), SRC.indexOf('Run visible tests in-browser'))
    expect(run).toContain('labApi.codeRun(sessionId')
    expect(run).toContain('formatSqlRun(res)')
    expect(run).not.toContain('setSolved')
    expect(run).not.toContain('onSolved')
    expect(API).toContain('/code-run/')
  })

  it('sends the files and the entrypoint so the server can apply its own read-only fixture', () => {
    expect(SRC).toMatch(/labApi\.codeRun\(sessionId, \{ language, files, entrypoint \}\)/)
  })

  it('hides the small-screen sheet from the lg breakpoint up', () => {
    expect(CSS).toMatch(/@media \(min-width: 1024px\)\s*\{[^}]*\.vsc-right-panel-drawer[^}]*display:\s*none/s)
  })
})
