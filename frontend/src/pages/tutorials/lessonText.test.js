import { describe, expect, it } from 'vitest'
import { shellSession, withoutRepeatedHeading } from './lessonText'

describe('shellSession', () => {
  it('keeps every command of a session with its output', () => {
    const lines = ['$ ctr version', 'Client:', '$ ctr plugins ls \\', '    --quiet', 'ok']
    const s = shellSession(lines)
    expect(s.rows.map((r) => r.text)).toEqual(lines)
    expect(s.rows.map((r) => r.command)).toEqual([true, false, true, true, false])
    expect(s.copyText).toBe('ctr version\nctr plugins ls \\\n    --quiet')
  })

  it('leaves a commented script as code', () => {
    expect(shellSession(['# list nodes', 'kubectl get nodes'])).toBeNull()
  })
})

describe('withoutRepeatedHeading', () => {
  it('drops only the card heading', () => {
    expect(withoutRepeatedHeading('## Overview\n\nText', 'Overview')).toBe('\nText')
    expect(withoutRepeatedHeading('## Other\nText', 'Overview')).toBe('## Other\nText')
  })
})
