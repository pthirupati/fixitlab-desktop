// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { isDesktopHiddenPath } from './AppRouter'
import MainLayout from '../components/layout/MainLayout'

afterEach(cleanup)

describe('removed web-only routes never 404', () => {
  it.each([
    '/login', '/register', '/pricing', '/payment', '/subscriptions', '/team', '/admin', '/admin/users',
    '/blog/some-post', '/contact', '/community', '/leaderboard',
    '/mock-interviews', '/interviews/invite/abc', '/interviews/compare', '/interviews/templates',
    '/interviews/analytics', '/interviews/async/9', '/auth/callback/github', '/verify-certificate',
  ])('%s is redirected', (p) => {
    expect(isDesktopHiddenPath(p)).toBe(true)
  })

  it.each([
    '/', '/dashboard', '/technologies', '/technologies/linux', '/scenarios', '/scenarios/x', '/lab/1', '/tutorials',
    '/projects', '/certifications', '/interviews', '/interviews/setup', '/interviews/campaign/3',
    '/interviews/room/4', '/interviews/round/4/report', '/achievements', '/bookmarks', '/lab-history',
    '/profile', '/desktop', '/cmdb', '/datacenter-estate', '/about', '/support', '/faq', '/terms', '/privacy',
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
      'Home', 'Dashboard', 'Technologies', 'Learning Paths', 'Scenarios', 'Tutorials', 'Projects', 'Workspaces', 'Playgrounds', 'Lab consoles', 'Certifications',
      'Interviews', 'Achievements', 'Bookmarks', 'Notes', 'Notifications', 'Ticket Board', 'Company CMDB', 'Datacenters', 'Service Operations', 'History', 'Profile', 'Settings & Updates',
    ])
    for (const banned of ['Pricing', 'Subscriptions', 'My Team', 'Leaderboard', 'Community', 'Admin Panel', 'Help & Support']) {
      expect(screen.queryByText(banned)).toBeNull()
    }
  })

  it.each([
    ['/technologies/gpu', 'Technologies'],
    ['/technologies/amd', 'Technologies'],
    ['/kubernetes', 'Technologies'],
    ['/technologies/linux', 'Technologies'],
    ['/journeys/amd-rocm-operations', 'Learning Paths'],
  ])('highlights one entry for %s', (at, label) => {
    render(
      <MemoryRouter initialEntries={[at]}>
        <Routes><Route element={<MainLayout />}><Route path="*" element={<p>page</p>} /></Route></Routes>
      </MemoryRouter>,
    )
    const nav = screen.getAllByRole('navigation', { name: 'Main navigation' })[0]
    expect([...nav.querySelectorAll('[aria-current="page"]')].map((a) => a.textContent.trim())).toEqual([label])
  })

  it('marks only the current section as active', () => {
    render(
      <MemoryRouter initialEntries={['/scenarios']}>
        <Routes><Route element={<MainLayout />}><Route path="/scenarios" element={<p>page</p>} /></Route></Routes>
      </MemoryRouter>,
    )
    const nav = screen.getAllByRole('navigation', { name: 'Main navigation' })[0]
    expect([...nav.querySelectorAll('[aria-current="page"]')].map((a) => a.textContent.trim())).toEqual(['Scenarios'])
  })
})
