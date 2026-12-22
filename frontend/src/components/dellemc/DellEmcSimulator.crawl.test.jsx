// @vitest-environment jsdom
/**
 * Exhaustive button crawl. State comes from the REAL engine (fixtures dumped from netapp_engine), every nav page is
 * opened, every enabled button is clicked, and every dialog is submitted. Failure = a render crash, a console error,
 * an API method that does not exist, or a click that throws.
 */
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, cleanup, act, fireEvent } from '@testing-library/react'
import { writeFileSync } from 'node:fs'
import fixtures from './__fixtures__/states.json'

const calls = []
const recorded = {}
let currentState = null
vi.mock('../../api/client', () => ({
  default: {
    get: vi.fn(async () => ({ data: { state: currentState } })),
    post: vi.fn(async (url, body) => {
      if (body && body.action) { calls.push([body.action, body.payload]); (recorded[body.action] ||= []).push(body.payload) }
      return { data: { ok: true, message: 'ok', state: { state: currentState } } }
    }),
  },
}))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }, Toaster: () => null }))

const SKIP_BUTTON = /^(close|cancel|stop|exit|back|hide|sign out)/i
let DellEmcSimulator

async function mount(slug) {
  await act(async () => { render(<DellEmcSimulator sessionId="s1" scenario={{ slug }} />) })
}
const navLabels = () => [...document.querySelectorAll('.de-sidebar .sim-sidebar-item')]

describe('Dell EMC console: every page renders and every button is wired', () => {
  let errors
  beforeEach(async () => {
    errors = []
    vi.spyOn(console, 'error').mockImplementation((...a) => { errors.push(a.map(String).join(' ').slice(0, 300)) })
    ;({ default: DellEmcSimulator } = await import('./DellEmcSimulator'))
  })
  afterEach(() => { cleanup(); vi.restoreAllMocks(); calls.length = 0 })

  for (const [slug, state] of Object.entries(fixtures)) {
    it(`crawls ${slug}`, async () => {
      currentState = state
      await mount(slug)
      const visited = new Set()
      const problems = []
      let clicked = 0
      const nextLabel = () => navLabels().map((b) => b.textContent.trim()).find((l) => l && !visited.has(l))
      let label
      while ((label = nextLabel())) {
        visited.add(label)
        const btn = [...document.querySelectorAll('.de-sidebar .sim-sidebar-item')].find((b) => b.textContent.trim() === label)
        if (!btn) continue
        try { await act(async () => { fireEvent.click(btn) }) } catch (e) { problems.push(`nav ${label}: ${e.message}`); continue }
        const pageText = document.body.textContent
        if (/something went wrong|cannot read properties|is not a function|undefined is not/i.test(pageText)) problems.push(`nav ${label}: error text on page`)
        // click every other enabled button on the page, then submit any dialog that opened
        const buttons = [...document.querySelectorAll('main button, [class*=content] button')].filter((b) => !b.disabled && !SKIP_BUTTON.test(b.textContent.trim()))
        for (let i = 0; i < buttons.length; i++) {
          const fresh = [...document.querySelectorAll('main button, [class*=content] button')].filter((b) => !b.disabled && !SKIP_BUTTON.test(b.textContent.trim()))
          const target = fresh[i]
          if (!target) break
          const name = target.textContent.trim() || target.getAttribute('aria-label') || '(icon)'
          try {
            await act(async () => { fireEvent.click(target) })
            clicked += 1
            const dialog = document.querySelector('[role=dialog], .na-modal, [class*=modal]')
            if (dialog) {
              for (const inp of dialog.querySelectorAll('input')) {
                if (['checkbox', 'radio', 'hidden', 'submit'].includes(inp.type) || inp.disabled) continue
                const v = inp.type === 'number' ? (inp.value && Number(inp.value) > 0 ? String(Number(inp.value)) : '12') : (inp.value || (/ip|client|address|match/i.test(inp.getAttribute('aria-label') || inp.placeholder || '') ? '10.0.20.15' : 'sample1'))
                await act(async () => { fireEvent.change(inp, { target: { value: v } }) })
              }
              for (const sel of dialog.querySelectorAll('select')) {
                const opt = [...sel.options].find((o) => o.value)
                if (opt && !sel.disabled) await act(async () => { fireEvent.change(sel, { target: { value: sel.value || opt.value } }) })
              }
              const submit = [...dialog.querySelectorAll('button')].reverse().find((b) => !b.disabled && !/^(cancel|close)/i.test(b.textContent.trim()) && b.textContent.trim())
              if (submit) await act(async () => { fireEvent.click(submit) })
              const close = [...document.querySelectorAll('[role=dialog] button, .na-modal button')].find((b) => /^(cancel|close)/i.test(b.textContent.trim()) || b.getAttribute('aria-label')?.match(/close/i))
              if (close) await act(async () => { fireEvent.click(close) })
            }
          } catch (e) { problems.push(`${label} › ${name}: ${e.message}`) }
        }
        // return to a clean state for the next page
      }
      console.log(slug, 'pages', visited.size, 'buttons clicked', clicked, 'api calls', calls.length, 'distinct', [...new Set(calls.map((c) => c[0]))].length)
      writeFileSync(`/private/tmp/claude-502/-Users-tponguluri-fixitlab/7abd2d01-40ee-4ac6-b941-4db6210638d4/scratchpad/dm_crawl_calls_${slug}.json`, JSON.stringify(calls))
      expect(clicked).toBeGreaterThan(60)
      const real = errors.filter((e) => !/act\(|not wrapped in act|Warning: Each child|validateDOMNesting|Not implemented/i.test(e))
      expect({ problems, errors: real.slice(0, 8) }).toEqual({ problems: [], errors: [] })
    }, 120000)
  }
})
