// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { applyA11yPrefs, readA11yPrefs, saveA11yPrefs } from './a11yPrefs'

describe('accessibility preferences', () => {
  afterEach(() => { localStorage.clear(); applyA11yPrefs() })

  it('are kept and applied to the document', () => {
    saveA11yPrefs({ textSize: 125, reduceMotion: true, highContrast: false })
    expect(document.documentElement.style.fontSize).toBe('125%')
    expect(document.documentElement.hasAttribute('data-reduce-motion')).toBe(true)
    expect(document.documentElement.hasAttribute('data-high-contrast')).toBe(false)
    expect(readA11yPrefs().textSize).toBe(125)
  })

  it('ignore stored values that are not offered', () => {
    localStorage.setItem('fixitlab-a11y', '{"textSize":900}')
    expect(readA11yPrefs().textSize).toBe(100)
  })
})
