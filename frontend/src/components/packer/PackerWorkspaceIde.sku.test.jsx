// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

const publish = vi.fn(async (_id, body) => ({ boot_resource: { name: body.name } }))
vi.mock('../../api/baremetal', () => ({
  baremetalApi: { getState: vi.fn(async () => ({})), login: vi.fn(async () => ({})), publishBootResource: (...a) => publish(...a) },
}))
vi.mock('../../api/packer', () => ({ packerApi: { getFactoryState: vi.fn(async () => ({})) } }))
vi.mock('../ide/CodeEditor', () => ({ default: () => null }))
vi.mock('../LabTerminal', () => ({ default: () => null, scheduleReadySend: () => () => {} }))
vi.mock('./PackerCiPipelinePanel', () => ({ default: () => null }))

import PackerWorkspaceIde from './PackerWorkspaceIde'

afterEach(() => { cleanup(); sessionStorage.clear() })

describe('Packer image SKU', () => {
  it('lets the learner publish every SKU of the matrix lab', async () => {
    render(<PackerWorkspaceIde sessionId="s1" scenario={{ slug: 'ai-infra-imagedev-matrix-h100-h200-b300-mi300' }} />)
    const select = screen.getByLabelText('Image SKU')
    for (const sku of ['h100', 'h200', 'mi300', 'b300']) {
      fireEvent.change(select, { target: { value: sku } })
      fireEvent.click(screen.getByRole('button', { name: /^Publish to MAAS/ }))
      await waitFor(() => expect(publish).toHaveBeenLastCalledWith('s1', expect.objectContaining({ sku, name: `custom/${sku}-jammy` })))
    }
  })
})

describe('Packer workspace dialog', () => {
  it('is a named dialog that takes focus and closes on Escape, but not from a field', () => {
    const onExit = vi.fn()
    render(<PackerWorkspaceIde sessionId="s1" scenario={{ slug: 'ai-infra-packer' }} onExit={onExit} />)
    const dialog = screen.getByRole('dialog', { name: 'Packer Image Factory' })
    expect(document.activeElement).toBe(dialog)
    fireEvent.keyDown(screen.getByLabelText('Image SKU'), { key: 'Escape' })
    expect(onExit).not.toHaveBeenCalled()
    fireEvent.keyDown(dialog, { key: 'Escape' })
    expect(onExit).toHaveBeenCalledTimes(1)
  })
})
