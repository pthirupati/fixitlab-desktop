// @vitest-environment jsdom
import { forwardRef, useImperativeHandle } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

// Edit, Run, preview and grade must all use the latest code, and a saved draft must carry
// the time it was written so an older copy can never come back.

const api = vi.hoisted(() => ({
  getCodingSpec: vi.fn(), saveIdeDraft: vi.fn(), codeValidate: vi.fn(), codeRun: vi.fn(), codeMentor: vi.fn(),
}))
vi.mock('../../api/labs', () => ({ labApi: api }))
vi.mock('./CodeEditor', () => ({
  default: forwardRef(function Editor({ value, onChange }, ref) {
    useImperativeHandle(ref, () => ({ getValue: () => value }))
    return <textarea aria-label="code" value={value} onChange={(e) => onChange(e.target.value)} />
  }),
  computeDiagnostics: () => [],
}))
vi.mock('./IdeLocalTerminal', () => ({ default: forwardRef(function Term() { return null }) }))
vi.mock('./IdeApiClientPanel', () => ({ default: () => null }))

import CodingIDE from './CodingIDE'

const spec = (body) => ({
  spec: {
    language: 'html',
    entrypoint: 'solution.js',
    files: [
      { path: 'index.html', content: `<!DOCTYPE html><html><head></head><body>${body}</body></html>` },
      { path: 'solution.js', content: '// harness', readonly: true },
    ],
    visible_tests: [],
  },
})

const frame = () => screen.getAllByTitle('HTML preview')[0]

beforeEach(() => {
  localStorage.clear()
  api.saveIdeDraft.mockResolvedValue({})
  api.getCodingSpec.mockImplementation(async (id) => spec(`<p>starter ${id}</p>`))
  api.codeValidate.mockResolvedValue({ passed: false, tests: [], passed_count: 0, total_count: 1 })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CodingIDE uses the latest code', () => {
  it('shows an edit in the preview, grades it and saves it with its edit time', async () => {
    render(<CodingIDE sessionId="s1" scenario={{ title: 'Lab' }} />)
    const code = await screen.findByLabelText('code')
    await waitFor(() => expect(code.value).toContain('starter s1'))
    fireEvent.change(code, { target: { value: '<p>edited page</p>' } })
    await waitFor(() => expect(frame().getAttribute('srcdoc')).toContain('edited page'))

    fireEvent.click(screen.getByText('Check Solution'))
    await waitFor(() => expect(api.codeValidate).toHaveBeenCalled())
    expect(api.codeValidate.mock.calls[0][1].files['index.html']).toBe('<p>edited page</p>')
    const [, saved, ts] = api.saveIdeDraft.mock.calls.at(-1)
    expect(saved['index.html']).toBe('<p>edited page</p>')
    expect(typeof ts).toBe('number')
  })

  it('saves the last edit to the server when the lab is left before the autosave delay', async () => {
    const view = render(<CodingIDE sessionId="s1" scenario={{ title: 'Lab' }} />)
    const code = await screen.findByLabelText('code')
    fireEvent.change(code, { target: { value: '<p>typed then left</p>' } })
    view.unmount()
    expect(api.saveIdeDraft).toHaveBeenCalledWith('s1', { 'index.html': '<p>typed then left</p>' }, expect.any(Number))
  })

  it('never carries one lab into the next', async () => {
    const view = render(<CodingIDE sessionId="s1" scenario={{ title: 'Lab' }} />)
    fireEvent.change(await screen.findByLabelText('code'), { target: { value: '<p>lab one work</p>' } })
    view.rerender(<CodingIDE sessionId="s2" scenario={{ title: 'Lab' }} />)
    await waitFor(() => expect(screen.getByLabelText('code').value).toContain('starter s2'))
    for (const [id, files] of api.saveIdeDraft.mock.calls) {
      if (id === 's2') expect(files['index.html']).not.toContain('lab one work')
    }
  })

  it('says when a result belongs to older code', async () => {
    render(<CodingIDE sessionId="s1" scenario={{ title: 'Lab' }} />)
    const code = await screen.findByLabelText('code')
    fireEvent.click(screen.getByText('Check Solution'))
    await waitFor(() => expect(api.codeValidate).toHaveBeenCalled())
    expect(screen.queryByTestId('ide-stale-result')).toBeNull()
    fireEvent.change(code, { target: { value: '<p>changed</p>' } })
    expect((await screen.findByTestId('ide-stale-result')).textContent).toContain('Check Solution again')
  })
})
