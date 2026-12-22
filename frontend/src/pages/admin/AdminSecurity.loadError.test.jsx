// @vitest-environment jsdom
// Regression: when GET /api/admin/security/ failed, AdminSecurity left
// loading=false / metrics=null and the `loading || !metrics` guard rendered the
// spinner forever (observed live: /admin/security + /admin dashboard never settle).
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, waitFor, fireEvent } from '@testing-library/react'

const getSecurityMetrics = vi.fn()
vi.mock('../../api/admin', () => ({ adminApi: { getSecurityMetrics: (...a) => getSecurityMetrics(...a) } }))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))

import AdminSecurity from './AdminSecurity'

afterEach(() => { cleanup(); getSecurityMetrics.mockReset() })

describe('AdminSecurity load failure', () => {
  it('shows an error with Retry instead of an endless spinner, and Retry reloads', async () => {
    getSecurityMetrics.mockRejectedValueOnce(new Error('500'))
    render(<AdminSecurity />)
    await waitFor(() => expect(screen.getByText('Security metrics are unavailable')).toBeTruthy())
    expect(document.querySelector('.animate-spin')).toBeNull()

    getSecurityMetrics.mockReturnValueOnce(new Promise(() => {})) // retry in flight
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(getSecurityMetrics).toHaveBeenCalledTimes(2))
    expect(document.querySelector('.animate-spin')).not.toBeNull() // loading again, not the error
  })
})
