import { describe, it, expect } from 'vitest'
import { safeHref, safeRedirectUrl, safeImgSrc } from './safeUrl'
import { safeNextParam } from '../pages/auth/Login'

describe('safeHref', () => {
  it.each([
    'javascript:alert(1)', 'JaVaScRiPt:alert(1)', ' javascript:alert(1)', 'java\tscript:alert(1)',
    'java\nscript:alert(1)', 'data:text/html,<script>alert(1)</script>', 'vbscript:x', 'blob:https://x/y',
    'file:///etc/passwd', '//evil.test/x', '/\\evil.test', 42, null, undefined, '',
  ])('rejects %j', (v) => {
    expect(safeHref(v)).toBe('#')
  })
  it.each(['https://example.com/a?b=1', 'http://example.com', 'mailto:a@b.co', '/payment?x=1', '#top'])('allows %s', (v) => {
    expect(safeHref(v)).toBe(v)
  })
})

describe('safeRedirectUrl / safeImgSrc', () => {
  it('uses the fallback for non-http redirects', () => {
    expect(safeRedirectUrl('javascript:alert(1)', '/pricing')).toBe('/pricing')
    expect(safeRedirectUrl('mailto:a@b.co', '/pricing')).toBe('/pricing')
    expect(safeRedirectUrl('https://checkout.stripe.com/c/pay/abc')).toBe('https://checkout.stripe.com/c/pay/abc')
  })
  it('allows raster data URIs and blocks svg/html data URIs for img src', () => {
    expect(safeImgSrc('data:image/png;base64,AAAA')).toMatch(/^data:image\/png/)
    expect(safeImgSrc('data:image/svg+xml;base64,AAAA')).toBe('')
    expect(safeImgSrc('javascript:alert(1)')).toBe('')
    expect(safeImgSrc('/media/x.png')).toBe('/media/x.png')
  })
})

describe('safeNextParam control-character hardening', () => {
  it('rejects tab/newline/backslash tricks that browsers normalise to //host', () => {
    expect(safeNextParam('?next=%2F%09%2Fevil.test')).toBeNull()
    expect(safeNextParam('?next=%2F%0A%2Fevil.test')).toBeNull()
    expect(safeNextParam('?next=%2Ffoo%5Cbar')).toBeNull()
    expect(safeNextParam('?next=%2Fdashboard')).toBe('/dashboard')
  })
})
