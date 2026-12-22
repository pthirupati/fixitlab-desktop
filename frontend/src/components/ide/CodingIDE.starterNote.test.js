// @vitest-environment node
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

// Java-titled labs are graded as JavaScript (no JDK in the sandbox) and say so in
// coding_spec.starter_note. The API sends it; the IDE must actually show it.
const SRC = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'CodingIDE.jsx'), 'utf8')

describe('starter_note is learner-visible', () => {
  it('renders spec.starter_note in the Task panel', () => {
    expect(SRC).toMatch(/spec\?\.starter_note/)
    expect(SRC).toContain('data-testid="starter-note"')
  })
})
