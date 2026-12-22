// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../../api/soc', () => {
  const ok = vi.fn(() => Promise.resolve({ ok: true }))
  return { socApi: { setDisposition: ok, escalateIncident: ok, closeIncident: ok, quarantineHost: ok, blockIp: ok, resetCredentials: ok, disableAccount: ok, purgeEmail: ok, runPlaybook: ok } }
})

import { socApi } from '../../api/soc'
import { AlertWorkPanel, EvidenceTray, PlaybookRunner, renderSocCaseworkPage } from './SocCasework'

const st = {
  graded: true,
  vocab: { dispositions: ['true_positive', 'false_positive'], attack_types: ['none', 'brute_force'], severities: ['high', 'critical'], resolutions: ['contained', 'false_positive'] },
  teams: [{ id: 'ir-tier2', name: 'Incident Response (Tier 2)' }],
  assets: [{ name: 'ws-1', role: 'workstation', criticality: 'normal', quarantined: false }],
  accounts: [{ user: 'carol', role: 'employee', enabled: true }],
  mailboxes: [{ id: 'M-1', sender: 'a@b.example', subject: 's', recipients: ['carol'], status: 'delivered' }],
  incidents: [], services: [], blocked_ips: [], blocked_domains: [],
}

describe('SOC casework controls send what the analyst chose', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('records a disposition with the evidence tray, then escalates with severity and owner', async () => {
    const run = vi.fn((fn) => fn())
    render(<AlertWorkPanel alert={{ id: 'AL-1', status: 'new' }} st={st} sessionId="s1" busy={false} run={run} tray={['L-1', 'L-2']} />)
    expect(screen.getByRole('button', { name: /Record disposition/ }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Disposition'), { target: { value: 'true_positive' } })
    fireEvent.change(screen.getByLabelText('Attack type'), { target: { value: 'brute_force' } })
    fireEvent.click(screen.getByRole('button', { name: /Record disposition/ }))
    await waitFor(() => expect(socApi.setDisposition).toHaveBeenCalledWith('s1', expect.objectContaining({ alertId: 'AL-1', disposition: 'true_positive', attackType: 'brute_force', evidence: ['L-1', 'L-2'] })))
    expect(screen.getByRole('button', { name: /^Escalate/ }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Incident severity'), { target: { value: 'critical' } })
    fireEvent.change(screen.getByLabelText('Owning team'), { target: { value: 'ir-tier2' } })
    fireEvent.click(screen.getByRole('button', { name: /^Escalate/ }))
    await waitFor(() => expect(socApi.escalateIncident).toHaveBeenCalledWith('s1', 'AL-1', 'critical', 'ir-tier2'))
  })

  it('closing needs a resolution and sends the summary', async () => {
    const run = vi.fn((fn) => fn())
    render(<AlertWorkPanel alert={{ id: 'AL-1', status: 'triaged' }} st={st} sessionId="s1" busy={false} run={run} tray={[]} />)
    fireEvent.change(screen.getByLabelText('Resolution'), { target: { value: 'contained' } })
    fireEvent.change(screen.getByLabelText('Closing summary'), { target: { value: 'Blocked and verified.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(socApi.closeIncident).toHaveBeenCalledWith('s1', undefined, 'AL-1', 'contained', 'Blocked and verified.'))
  })

  it('shows and removes evidence in the tray', () => {
    const onRemove = vi.fn()
    render(<EvidenceTray tray={['L-9']} onRemove={onRemove} onClear={() => {}} />)
    fireEvent.click(screen.getByLabelText('Remove L-9 from evidence'))
    expect(onRemove).toHaveBeenCalledWith('L-9')
  })

  it('identity, mail and containment pages call the matching engine actions', async () => {
    const run = vi.fn((fn) => fn())
    const forms = { isolate: 'ws-1', ip: '203.0.113.5' }
    const page = (nav) => renderSocCaseworkPage({ nav, st, sessionId: 's1', busy: false, run, forms, setForm: () => {} })
    const { unmount } = render(page('identity'))
    fireEvent.click(screen.getByLabelText('Reset credentials for carol'))
    fireEvent.click(screen.getByLabelText('Disable carol'))
    await waitFor(() => expect(socApi.resetCredentials).toHaveBeenCalledWith('s1', 'carol'))
    expect(socApi.disableAccount).toHaveBeenCalledWith('s1', 'carol')
    unmount()
    const mail = render(page('mail'))
    fireEvent.click(screen.getByLabelText('Purge M-1'))
    await waitFor(() => expect(socApi.purgeEmail).toHaveBeenCalledWith('s1', 'M-1'))
    mail.unmount()
    render(page('containment'))
    fireEvent.click(screen.getByRole('button', { name: /Isolate host/ }))
    fireEvent.click(screen.getByRole('button', { name: /Block IP/ }))
    await waitFor(() => expect(socApi.quarantineHost).toHaveBeenCalledWith('s1', 'ws-1'))
    expect(socApi.blockIp).toHaveBeenCalledWith('s1', '203.0.113.5')
  })

  it('a graded playbook needs an explicit target', async () => {
    const run = vi.fn((fn) => fn())
    render(<PlaybookRunner pb={{ id: 'pb-malware-contain', name: 'Malware Containment', target_kind: 'host' }} st={st} sessionId="s1" busy={false} run={run} graded />)
    expect(screen.getByRole('button', { name: /Run/ }).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Target for Malware Containment'), { target: { value: 'ws-1' } })
    fireEvent.click(screen.getByRole('button', { name: /Run/ }))
    await waitFor(() => expect(socApi.runPlaybook).toHaveBeenCalledWith('s1', 'pb-malware-contain', 'ws-1'))
  })
})
