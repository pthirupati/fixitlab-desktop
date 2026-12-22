// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import DcServerChassis3D, { CrashCartMonitor } from './DcServerChassis3D'

const SERVER = {
  id: 'srv-1', hostname: 'web-01', vendor: 'Dell', model: 'R750', power_state: 'on',
  components: { dimm: 'failed' }, power_feeds: ['A', 'B'],
  motherboard: {
    cover_open: false,
    dimm_slots: [{ id: 'A1', populated: true, status: 'failed', clips_locked: true, ecc_corrections_24h: 128, module: '32GB' }],
    pcie_slots: [], cpu_sockets: [],
  },
  hardware: { psus: [{ id: 'PSU1', status: 'healthy', watts: 1400 }, { id: 'PSU2', status: 'healthy', watts: 1400 }], cables: [{ id: 'C1', type: 'DAC', port: 'eth0', status: 'seated' }], fans: [], storage: [] },
  bios: { post_state: 'idle', post_log: [] }, bmc: { product: 'iDRAC9' },
}

describe('DcServerChassis3D (panel path, WebGL off)', () => {
  afterEach(() => cleanup())

  it('lists parts with their LED state and runs a real api call for an action', async () => {
    const api = { toggleChassisCover: vi.fn().mockResolvedValue({ ok: true, message: 'Chassis cover toggled' }) }
    const onRun = vi.fn((fn) => fn())
    render(<DcServerChassis3D server={SERVER} sessionId="s1" api={api} webglOk={false} onRun={onRun} onClose={() => {}} />)
    expect(screen.getByTestId('part-A1').getAttribute('data-led')).toBe('amber-blink')
    fireEvent.click(screen.getByTestId('cover-toggle'))
    await waitFor(() => expect(api.toggleChassisCover).toHaveBeenCalledWith('s1', 'srv-1'))
    await waitFor(() => expect(screen.getByTestId('chassis-result').textContent).toMatch(/Chassis cover toggled/))
  })

  it('disables DIMM work while the cover is closed and enables it once open', () => {
    const { rerender } = render(<DcServerChassis3D server={SERVER} sessionId="s1" api={{}} webglOk={false} onClose={() => {}} />)
    fireEvent.click(screen.getByTestId('part-A1'))
    expect(screen.getByTestId('act-dimm-reseat').disabled).toBe(true)
    rerender(<DcServerChassis3D server={{ ...SERVER, motherboard: { ...SERVER.motherboard, cover_open: true } }} sessionId="s1" api={{}} webglOk={false} onClose={() => {}} />)
    expect(screen.getByTestId('act-dimm-reseat').disabled).toBe(false)
  })

  it('surfaces a backend refusal instead of claiming success', async () => {
    const api = { replaceDimmSlot: vi.fn().mockResolvedValue({ ok: false, error: 'DIMMs are not hot-swappable' }) }
    const s = { ...SERVER, motherboard: { ...SERVER.motherboard, cover_open: true } }
    render(<DcServerChassis3D server={s} sessionId="s1" api={api} webglOk={false} onClose={() => {}} />)
    fireEvent.click(screen.getByTestId('part-A1'))
    fireEvent.click(screen.getByTestId('act-dimm-replace'))
    await waitFor(() => expect(screen.getByTestId('chassis-result').textContent).toMatch(/Refused: DIMMs are not hot-swappable/))
  })

  it('opens the crash cart with backend POST text and runs POST through the api', async () => {
    const api = { biosRunPost: vi.fn().mockResolvedValue({ ok: true, message: 'POST complete' }) }
    render(<DcServerChassis3D server={SERVER} sessionId="s1" api={api} webglOk={false} onClose={() => {}} />)
    fireEvent.click(screen.getByTestId('cart-toggle'))
    expect(screen.getByTestId('crash-cart-screen').textContent).toMatch(/No POST output recorded/)
    fireEvent.click(screen.getByText('Run POST'))
    await waitFor(() => expect(api.biosRunPost).toHaveBeenCalledWith('s1', 'srv-1'))
  })

  it('crash cart disables POST/BIOS when the host is off', () => {
    render(<CrashCartMonitor server={{ ...SERVER, power_state: 'off' }} />)
    expect(screen.getByText('Run POST').disabled).toBe(true)
    expect(screen.getByTestId('crash-cart-screen').textContent).toMatch(/No video signal/)
  })

  it('closes on Escape', () => {
    const onClose = vi.fn()
    render(<DcServerChassis3D server={SERVER} sessionId="s1" api={{}} webglOk={false} onClose={onClose} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })
})
