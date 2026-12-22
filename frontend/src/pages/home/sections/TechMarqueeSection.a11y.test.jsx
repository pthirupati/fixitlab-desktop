// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, cleanup, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import TechMarqueeSection from './TechMarqueeSection'

const techs = [
  { id: 1, slug: 'linux', name: 'Linux', scenario_count: 12 },
  { id: 2, slug: 'docker', name: 'Docker', scenario_count: 7 },
]

describe('TechMarqueeSection keyboard accessibility', () => {
  afterEach(() => cleanup())

  it('exposes each technology once to the keyboard: the looping duplicate is inert and aria-hidden', () => {
    const { container } = render(<MemoryRouter><TechMarqueeSection technologies={techs} /></MemoryRouter>)
    const tracks = container.querySelectorAll('.fx-marquee-track')
    expect(tracks).toHaveLength(2)
    expect(tracks[0].hasAttribute('inert')).toBe(false)
    expect(tracks[1].getAttribute('aria-hidden')).toBe('true')
    expect(tracks[1].hasAttribute('inert')).toBe(true)
    // the accessible tree has one link per technology
    expect(screen.getAllByRole('link')).toHaveLength(techs.length)
  })
})
