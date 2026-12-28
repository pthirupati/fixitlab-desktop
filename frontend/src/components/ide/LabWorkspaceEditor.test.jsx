// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

// CodeMirror does not take fireEvent.change, so a textarea stands in for it.
vi.mock('./CodeEditor', () => ({ default: ({ value, onChange }) => <textarea data-testid="editor-text" value={value} onChange={(e) => onChange(e.target.value)} /> }))

import LabWorkspaceEditor, { languageForPath } from './LabWorkspaceEditor'

afterEach(cleanup)

const load = vi.fn(async (path) => ({ ok: true, text: `# ${path}\n` }))

describe('LabWorkspaceEditor', () => {
  it('saves the edited file to the backend and then applies it', async () => {
    const save = vi.fn(async () => ({ ok: true }))
    const apply = vi.fn(async () => ({ ok: true, output: 'deployment.apps/api configured' }))
    render(<LabWorkspaceEditor testPrefix="t" paths={['api.yaml']} load={load} save={save} apply={apply} />)
    fireEvent.change(await screen.findByTestId('editor-text'), { target: { value: 'kind: Deployment\n' } })
    fireEvent.click(screen.getByTestId('t-file-apply'))
    await waitFor(() => expect(apply).toHaveBeenCalledWith('api.yaml', 'kind: Deployment\n'))
    expect(save).toHaveBeenCalledWith('api.yaml', 'kind: Deployment\n')
    expect((await screen.findByTestId('t-file-output')).textContent).toContain('configured')
  })

  it('does not apply when the save is refused, and shows why', async () => {
    const save = vi.fn(async () => ({ ok: false, error: 'file name must be a plain name' }))
    const apply = vi.fn()
    render(<LabWorkspaceEditor testPrefix="t" paths={['api.yaml']} load={load} save={save} apply={apply} />)
    fireEvent.change(await screen.findByTestId('editor-text'), { target: { value: 'x\n' } })
    fireEvent.click(screen.getByTestId('t-file-apply'))
    await waitFor(() => expect(screen.getByTestId('t-file-output').textContent).toContain('plain name'))
    expect(apply).not.toHaveBeenCalled()
  })

  it('keeps unsaved text when the editor is closed and opened again', async () => {
    const view = render(<LabWorkspaceEditor testPrefix="t" draftKey="keep-1" paths={['a.sh']} load={load} save={vi.fn()} />)
    fireEvent.change(await screen.findByTestId('editor-text'), { target: { value: 'echo hi\n' } })
    view.unmount()
    render(<LabWorkspaceEditor testPrefix="t" draftKey="keep-1" paths={['a.sh']} load={load} save={vi.fn()} />)
    expect((await screen.findByTestId('editor-text')).value).toBe('echo hi\n')
  })

  it('offers no apply button when the backend has nothing to apply', async () => {
    render(<LabWorkspaceEditor testPrefix="t" paths={['Dockerfile']} load={load} save={vi.fn()} />)
    await screen.findByTestId('editor-text')
    expect(screen.queryByTestId('t-file-apply')).toBeNull()
  })

  it('picks a language from the path or the shebang', () => {
    expect(languageForPath('api.yaml')).toBe('yaml')
    expect(languageForPath('/opt/jobs/run', '#!/bin/bash\n')).toBe('shell')
    expect(languageForPath('Dockerfile')).toBe('text')
  })
})
