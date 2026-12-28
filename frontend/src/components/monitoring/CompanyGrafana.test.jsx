import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import CompanyGrafana from './CompanyGrafana'

const items = [
  { id: 'web', name: 'web-prod-01', kind: 'vm', status: 'up', ip: '10.20.30.41', lab: '', cpu: [41], memory: [62], usage_source: 'vCenter performance samples', impacted_by: [] },
  { id: 'api', name: 'api-prod-01', kind: 'vm', status: 'degraded', ip: '10.20.30.42', lab: '', cpu: [], memory: [], impacted_by: ['datastore-ssd-01'] },
]

vi.mock('../company/useCompany', () => ({ useCompany: () => ({ data: { items }, error: '', load: () => {} }) }))

afterEach(cleanup)

describe('CompanyGrafana', () => {
  it('draws only figures the simulator reports and says so when there are none', () => {
    render(<CompanyGrafana />)
    expect(screen.getByText('CPU 41%')).toBeTruthy()
    expect(screen.getByText('Simulated: vCenter performance samples')).toBeTruthy()
    expect(screen.getByText(/No usage data: no running lab reports this machine/)).toBeTruthy()
    expect(screen.getByText('Affected by datastore-ssd-01')).toBeTruthy()
  })
})
