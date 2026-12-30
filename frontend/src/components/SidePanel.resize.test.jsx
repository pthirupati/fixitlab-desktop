import { describe, it, expect, vi } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../pages/SessionReplay', () => ({ default: () => <p>replay</p> }))

import SidePanel from './SidePanel'
import { useSidePanel } from '../store/sidePanelStore'

const resize = (width) => act(() => {
  window.innerWidth = width
  window.dispatchEvent(new Event('resize'))
})

describe('SidePanel width', () => {
  it('is clamped again when the window shrinks', () => {
    window.innerWidth = 1600
    render(<MemoryRouter><SidePanel /></MemoryRouter>)
    act(() => { useSidePanel.setState({ panel: { type: 'replay', sessionId: 's1' } }) })
    expect(screen.getByTestId('side-panel').style.width).toBe('760px')
    resize(600)
    expect(screen.getByTestId('side-panel').style.width).toBe('552px')
    act(() => { useSidePanel.setState({ panel: null }) })
  })
})
