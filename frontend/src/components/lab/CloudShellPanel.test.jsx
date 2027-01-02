// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeAll } from 'vitest'
import { render, cleanup, screen, fireEvent, act } from '@testing-library/react'
import CloudShellPanel from './CloudShellPanel'

beforeAll(() => { Element.prototype.scrollIntoView = vi.fn() })
afterEach(() => cleanup())

const type = async (value) => {
  const input = screen.getByPlaceholderText(/Type a command/)
  await act(async () => { fireEvent.change(input, { target: { value } }) })
  await act(async () => { fireEvent.submit(input.closest('form')) })
}

describe('Cloud Shell panel', () => {
  it('sends every cloud CLI line to the engine and parses none itself', async () => {
    const onRawLine = vi.fn(async () => ({ ok: true, stdout: 'from the engine' }))
    render(<CloudShellPanel provider="gcp" commands={['gcloud', 'gsutil', 'kubectl']} onRawLine={onRawLine} onClose={() => {}} />)
    for (const line of ['gcloud compute instances reset web01', 'gsutil ls', 'kubectl get pods', 'gcloud']) await type(line)
    expect(onRawLine.mock.calls.map(([l]) => l)).toEqual(['gcloud compute instances reset web01', 'gsutil ls', 'kubectl get pods', 'gcloud'])
  })

  it('says a program it does not have is not found', async () => {
    const onRawLine = vi.fn()
    render(<CloudShellPanel provider="azure" onRawLine={onRawLine} onClose={() => {}} />)
    await type('terraform plan')
    expect(screen.getByText('bash: terraform: command not found')).toBeTruthy()
    expect(onRawLine).not.toHaveBeenCalled()
  })
})
