// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import ErrorBoundary from './ErrorBoundary'

let renders = 0
function Bomb({ msg = 'boom' }) {
  renders += 1
  throw new Error(msg)
}

beforeEach(() => {
  renders = 0
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.stubGlobal('navigator', { ...navigator, sendBeacon: vi.fn() })
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('ErrorBoundary', () => {
  it('shows a recoverable fallback (not a white page) and does not re-render in a loop', () => {
    render(<ErrorBoundary><Bomb /></ErrorBoundary>)
    expect(screen.getByText('Something went wrong')).toBeTruthy()
    const afterFirst = renders
    expect(afterFirst).toBeLessThanOrEqual(6) // React retries a throwing render a fixed few times, never unbounded
    // A persistent failure on retry lands back on the fallback, one bounded attempt per click.
    fireEvent.click(screen.getByText('Try Again'))
    expect(screen.getByText('Something went wrong')).toBeTruthy()
    expect(renders - afterFirst).toBeLessThanOrEqual(6)
  })

  it('a chunk-load error with throwing sessionStorage still shows the fallback', () => {
    const reload = vi.fn()
    const realLoc = window.location
    Object.defineProperty(window, 'location', { value: { ...realLoc, reload }, configurable: true, writable: true })
    vi.stubGlobal('sessionStorage', { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } })
    render(<ErrorBoundary><Bomb msg="Failed to fetch dynamically imported module: /x.js" /></ErrorBoundary>)
    expect(screen.getByText('Something went wrong')).toBeTruthy()
    expect(reload).not.toHaveBeenCalled() // cannot rate-limit without storage, so no reload loop
    Object.defineProperty(window, 'location', { value: realLoc, configurable: true, writable: true })
  })

  it('renders the error message as text, never as HTML', () => {
    const { container } = render(<ErrorBoundary><Bomb msg={'<img src=x onerror=alert(1)>'} /></ErrorBoundary>)
    expect(container.querySelector('img')).toBeNull()
  })
})
