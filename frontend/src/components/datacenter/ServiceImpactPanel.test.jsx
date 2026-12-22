// @vitest-environment jsdom
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import ServiceImpactPanel, { ServiceImpactChip } from './ServiceImpactPanel'

const IMPACT = {
  healthy: 4, total: 6, sim_minutes: 12.0, note: 'Modelled services.',
  services: [
    { id: 'storefront', name: 'Storefront web tier', customer: 'Acme Retail', sla_pct: 99.95, status: 'degraded', reasons: ['web-prod-02: powered off'], down_minutes: 0, degraded_minutes: 12, budget_minutes: 21.6, budget_used_pct: 0, sla_breached: false },
    { id: 'orders-db', name: 'Orders database', customer: 'Acme Retail', sla_pct: 99.99, status: 'down', reasons: ['db-prod-01: powered off'], down_minutes: 6, degraded_minutes: 0, budget_minutes: 4.3, budget_used_pct: 139.5, sla_breached: true },
    { id: 'edge-cache', name: 'Edge cache', customer: 'Contoso Media', sla_pct: 99.9, status: 'up', reasons: [], down_minutes: 0, degraded_minutes: 0, budget_minutes: 43.2, budget_used_pct: 0, sla_breached: false },
  ],
}

describe('service impact UI', () => {
  afterEach(() => cleanup())

  it('shows each service with its customer, status, reason and SLA budget', () => {
    render(<ServiceImpactPanel impact={IMPACT} />)
    expect(screen.getByTestId('dc-service-storefront').getAttribute('data-status')).toBe('degraded')
    expect(screen.getByTestId('dc-service-orders-db').textContent).toMatch(/SLA breached/)
    expect(screen.getByTestId('dc-service-orders-db').textContent).toMatch(/db-prod-01: powered off/)
    expect(screen.getByTestId('dc-service-edge-cache').textContent).toMatch(/Healthy/)
  })

  it('the chip reports healthy/total and is coloured by the worst service', () => {
    let clicked = 0
    render(<ServiceImpactChip impact={IMPACT} onClick={() => { clicked += 1 }} />)
    const chip = screen.getByTestId('dc-service-chip')
    expect(chip.textContent).toMatch(/Services 4\/6/)
    expect(chip.className).toMatch(/red/)
    fireEvent.click(chip)
    expect(clicked).toBe(1)
  })

  it('renders nothing when the engine sends no impact', () => {
    const { container } = render(<><ServiceImpactChip impact={null} /><ServiceImpactPanel impact={null} /></>)
    expect(container.textContent).toBe('')
  })
})
