import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'

vi.mock('../../../api/client', () => ({ default: { post: vi.fn() } }))

import api from '../../../api/client'
import DirectoryAccountSignIn from './DirectoryAccountSignIn'
import { peoplesoftApi } from '../../../api/peoplesoft'
import { azureApi } from '../../../api/azure'
import { signedInAccount } from '../../../api/directoryAccount'

const open = () => fireEvent.click(screen.getByRole('button', { name: /directory account|directory:/i }))
const signIn = (name) => {
  fireEvent.change(screen.getByLabelText('Directory account name'), { target: { value: name } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

afterEach(cleanup)

describe('DirectoryAccountSignIn', () => {
  beforeEach(() => { sessionStorage.clear(); api.post.mockReset() })

  it('sends the console login action and remembers the account', async () => {
    api.post.mockResolvedValue({ data: { ok: true } })
    render(<DirectoryAccountSignIn console="azure" sessionId="s1" />)
    open()
    signIn('jsmith')
    await screen.findByText(/Signed in as jsmith/)
    expect(api.post).toHaveBeenCalledWith('/vmware/azure/sessions/s1/action/', { action: 'login', payload: { user: 'jsmith' } }, { silentError: true })
    expect(signedInAccount('azure', 's1')).toBe('jsmith')
  })

  it('shows the refusal of a disabled account', async () => {
    api.post.mockRejectedValue({ response: { data: { error: 'Sign-in failed: the directory account bob is disabled' } } })
    render(<DirectoryAccountSignIn console="gcp" sessionId="s1" />)
    open()
    signIn('bob')
    await screen.findByText(/bob is disabled/)
    expect(signedInAccount('gcp', 's1')).toBe('')
  })

  it('says so when a console without a sign-in does not know the name', async () => {
    api.post.mockRejectedValue({ response: { data: { error: 'Unknown action: login' } } })
    render(<DirectoryAccountSignIn console="aws" sessionId="s1" />)
    open()
    signIn('nobody')
    await screen.findByText(/nobody is not an account/)
  })

  it('signs out through the console\'s own account', async () => {
    api.post.mockResolvedValue({ data: { ok: true } })
    render(<DirectoryAccountSignIn console="netapp" sessionId="s1" />)
    open()
    signIn('jsmith')
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    await screen.findByText(/Signed out/)
    expect(api.post).toHaveBeenLastCalledWith('/vmware/netapp/sessions/s1/action/', { action: 'login', payload: { user: 'admin' } }, { silentError: true })
    expect(signedInAccount('netapp', 's1')).toBe('')
  })

  it('renders nothing without a lab session', () => {
    const { container } = render(<DirectoryAccountSignIn console="gcp" sessionId="" />)
    expect(container.innerHTML).toBe('')
  })
})

describe('console sign-in payloads', () => {
  beforeEach(() => { sessionStorage.clear(); api.post.mockReset(); api.post.mockResolvedValue({ data: { ok: true } }) })

  it('sends PeopleSoft\'s operator ID as `user` too, which the directory gate reads', async () => {
    await peoplesoftApi.login('s1', 'jsmith')
    expect(api.post.mock.calls[0][1]).toEqual({ action: 'login', payload: { oprid: 'jsmith', user: 'jsmith' } })
  })

  it('forgets the directory account when the console signs in as itself', async () => {
    sessionStorage.setItem('fixitlab_directory_azure_s1', 'jsmith')
    await azureApi.login('s1')
    expect(signedInAccount('azure', 's1')).toBe('')
  })
})
