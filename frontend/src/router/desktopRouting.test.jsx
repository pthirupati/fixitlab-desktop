// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { isDesktopHiddenPath } from './AppRouter'
import MainLayout from '../components/layout/MainLayout'

afterEach(cleanup)

describe('removed web-only routes never 404', () => {
  it.each([
    '/', '/login', '/register', '/pricing', '/payment', '/subscriptions', '/team', '/admin', '/admin/users',
    '/blog/some-post', '/about', '/faq', '/privacy', '/terms', '/community', '/leaderboard',
    '/mock-interviews', '/interviews/invite/abc', '/interviews/compare', '/interviews/templates',
    '/interviews/analytics', '/interviews/async/9', '/auth/callback/github', '/verify-certificate',
  ])('%s is redirected', (p) => {
    expect(isDesktopHiddenPath(p)).toBe(true)
  })

  it.each([
    '/dashboard', '/technologies', '/technologies/linux', '/scenarios', '/scenarios/x', '/lab/1', '/tutorials',
    '/projects', '/certifications', '/interviews', '/interviews/setup', '/interviews/campaign/3',
    '/interviews/room/4', '/interviews/round/4/report', '/achievements', '/bookmarks', '/lab-history',
    '/profile', '/desktop',
  ])('%s is kept', (p) => {
    expect(isDesktopHiddenPath(p)).toBe(false)
  })
})

describe('desktop navigation', () => {
  it('lists only the desktop sections', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Routes><Route element={<MainLayout />}><Route path="/dashboard" element={<p>page</p>} /></Route></Routes>
      </MemoryRouter>,
    )
    const nav = screen.getAllByRole('navigation', { name: 'Main navigation' })[0]
    const labels = [...nav.querySelectorAll('a')].map((a) => a.textContent.trim())
    expect(labels).toEqual([
      'Dashboard', 'Technologies', 'Scenarios', 'Tutorials', 'Projects', 'Certifications',
      'Interviews', 'Achievements', 'Bookmarks', 'History', 'Profile', 'Settings & Updates',
    ])
    for (const banned of ['Pricing', 'Subscriptions', 'My Team', 'Leaderboard', 'Community', 'Admin Panel', 'Help & Support']) {
      expect(screen.queryByText(banned)).toBeNull()
    }
  })
})
