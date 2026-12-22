// @vitest-environment jsdom
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, act } from '@testing-library/react'
import VmwareConsole from './VmwareConsole'

beforeEach(() => { Element.prototype.scrollTo = vi.fn() }) // jsdom has no scrollTo

afterEach(() => { cleanup(); try { sessionStorage.clear() } catch { /* jsdom */ } })

const VM = {
  id: 'vm-web', name: 'web-prod-01', hostname: 'web-prod-01.fixitlab.local', power: 'poweredOn', guest_os: 'Red Hat Enterprise Linux 8 (64-bit)',
  guest_os_version: 'RHEL 8.6', ip: '10.20.30.41', disk_gb: 80, memory_mb: 8192, cpu: 4, tools: 'notRunning',
  guest_engine: true, boot_failure: true, nics: [{ id: 'nic-0', connected: true }], disks: [],
}

// A guest in emergency mode opens straight at the maintenance shell, so the command line is available at once.
async function openShell(onGuestAction, vm = VM) {
  const { container } = render(<VmwareConsole vm={vm} labSessionId="lab-1" onClose={() => {}} onGuestAction={onGuestAction} />)
  await waitFor(() => expect(container.querySelector('input:not([aria-hidden])')).toBeTruthy())
  return container
}

const type = async (container, text) => {
  const input = container.querySelector('input:not([aria-hidden])')
  fireEvent.change(input, { target: { value: text } })
  await act(async () => { fireEvent.keyDown(input, { key: 'Enter' }) })
}

describe('console for a guest whose state lives in the engine', () => {
  it('sends each line to the engine and prints exactly what the engine answers', async () => {
    const onGuestAction = vi.fn(async () => ({ handled: true, lines: ['mount: / is now read-write by the engine'], exit: 0 }))
    const c = await openShell(onGuestAction)
    await type(c, 'mount -o remount,rw /')
    expect(onGuestAction).toHaveBeenCalledWith({ action: 'guest_exec', vm_id: 'vm-web', command: 'mount -o remount,rw /', silent: true })
    await waitFor(() => expect(screen.getByText(/read-write by the engine/)).toBeTruthy())
  })

  it('falls back to the browser shell for a line the engine does not model', async () => {
    const onGuestAction = vi.fn(async () => ({ handled: false }))
    const c = await openShell(onGuestAction)
    await type(c, 'pwd')
    await waitFor(() => expect(onGuestAction).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(c.textContent).toMatch(/\/root|\//))
    expect(onGuestAction.mock.calls.every(([a]) => a.action === 'guest_exec')).toBe(true)
  })

  it('falls back when the engine request fails', async () => {
    const onGuestAction = vi.fn(async () => { throw new Error('boom') })
    const c = await openShell(onGuestAction)
    await type(c, 'pwd')
    await waitFor(() => expect(c.textContent).toMatch(/\//))
  })

  it('does not fire the legacy one-word boot fix for these guests', async () => {
    const onGuestAction = vi.fn(async () => ({ handled: true, lines: [], exit: 0 }))
    const c = await openShell(onGuestAction)
    await type(c, 'fsck -n /dev/sda2')
    await waitFor(() => expect(onGuestAction).toHaveBeenCalled())
    expect(onGuestAction.mock.calls.some(([a]) => a.action === 'guest_fix_boot')).toBe(false)
  })

  it('keeps the legacy behaviour for a VM that is not engine-backed', async () => {
    const onGuestAction = vi.fn()
    const c = await openShell(onGuestAction, { ...VM, guest_engine: false })
    await type(c, 'fsck')
    await waitFor(() => expect(onGuestAction).toHaveBeenCalledWith({ action: 'guest_fix_boot', vm_id: 'vm-web' }))
  })
})
