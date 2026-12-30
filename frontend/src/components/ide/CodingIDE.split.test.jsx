// @vitest-environment jsdom
import { forwardRef, useImperativeHandle } from 'react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import CodingIDE from './CodingIDE'

const api = vi.hoisted(() => ({ getCodingSpec: vi.fn(), saveIdeDraft: vi.fn() }))
vi.mock('../../api/labs', () => ({ labApi: api }))
vi.mock('./CodeEditor', () => ({
  default: forwardRef(function Editor({ value, onChange, docPath, readOnly }, ref) {
    useImperativeHandle(ref, () => ({ getValue: () => value }))
    return <textarea aria-label={`code ${docPath}`} readOnly={readOnly} value={value} onChange={(e) => onChange(e.target.value)} />
  }),
  computeDiagnostics: () => [],
}))
vi.mock('./IdeLocalTerminal', () => ({ default: forwardRef(function Term() { return null }) }))
vi.mock('./IdeApiClientPanel', () => ({ default: () => null }))
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CodingIDE split editor', () => {
  it('edits a second file beside the first and closes again', async () => {
    localStorage.clear()
    api.saveIdeDraft.mockResolvedValue({})
    api.getCodingSpec.mockResolvedValue({ spec: {
      language: 'python', entrypoint: 'main.py', visible_tests: [],
      files: [{ path: 'main.py', content: 'import util\n' }, { path: 'util.py', content: 'x = 1\n' }],
    } })
    render(<CodingIDE sessionId="split" scenario={{ title: 'Lab' }} />)
    await screen.findByLabelText('code main.py')
    fireEvent.click(screen.getByRole('button', { name: 'Split' }))
    fireEvent.change(screen.getByLabelText('File in the second editor'), { target: { value: 'util.py' } })
    fireEvent.change(screen.getByLabelText('code util.py'), { target: { value: 'x = 2\n' } })
    await waitFor(() => expect(screen.getByLabelText('code util.py').value).toBe('x = 2\n'))
    expect(screen.getByLabelText('code main.py').value).toBe('import util\n')
    fireEvent.click(screen.getByRole('button', { name: 'Close split editor' }))
    expect(screen.queryByTestId('ide-split')).toBeNull()
  })
})
