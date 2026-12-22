import { describe, it, expect } from 'vitest'
import { isPromptPlaygroundLab } from './promptLabKind'

const pe = { slug: 'prompt-engineering' }

describe('isPromptPlaygroundLab', () => {
  it('opens the playground for a legacy rubric lesson', () => {
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: pe, coding_spec: { kind: 'prompt', prompt_config: {} } })).toBe(true)
    expect(isPromptPlaygroundLab({ coding_mode: true, coding_kind: 'prompt' })).toBe(true)
  })

  it('opens the playground for a prompt-engineering scenario that has no files', () => {
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: pe, coding_spec: {} })).toBe(true)
  })

  it('opens the code IDE for a pe-* lab that ships a solution file', () => {
    const lab = { coding_mode: true, technology: pe, coding_spec: { kind: 'fix', files: [{ path: 'solution.py', content: 'PROMPT = ""' }] } }
    expect(isPromptPlaygroundLab(lab)).toBe(false)
  })

  it('uses the coding_kind the lab-session payload carries, which has no coding_spec', () => {
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: pe, coding_kind: 'fix' })).toBe(false)
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: pe, coding_kind: 'impl' })).toBe(false)
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: pe, coding_kind: 'prompt' })).toBe(true)
  })

  it('never claims a scenario that is not coding_mode', () => {
    expect(isPromptPlaygroundLab({ coding_mode: false, technology: pe, coding_spec: { kind: 'prompt' } })).toBe(false)
    expect(isPromptPlaygroundLab(null)).toBe(false)
  })

  it('leaves other technologies to the code IDE', () => {
    expect(isPromptPlaygroundLab({ coding_mode: true, technology: { slug: 'ai-ml' }, coding_spec: { kind: 'fix', files: [{}] } })).toBe(false)
  })
})
