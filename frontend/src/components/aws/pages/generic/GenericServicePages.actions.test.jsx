// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'

vi.hoisted(() => {
  const mem = new Map()
  // jsdom's storage is a getter; make it replaceable.
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, writable: true, value: undefined })
  globalThis.localStorage = {
    getItem: (k) => (mem.has(String(k)) ? mem.get(String(k)) : null),
    setItem: (k, v) => { mem.set(String(k), String(v)) },
    removeItem: (k) => { mem.delete(String(k)) },
    clear: () => mem.clear(),
  }
})
vi.mock('../../../../api/awsSim', () => ({
  awsSimApi: { callAction: vi.fn(), getState: vi.fn(), syncAction: vi.fn(() => Promise.resolve(null)) },
}))
vi.mock('../../../../api/awsBridge', () => ({ notifyAwsBridge: vi.fn() }))

import { useAwsStore } from '../../store/awsStore'
import { awsCli } from '../../terminal/awscli'
import { GenericResourceDetail } from './GenericServicePages'

const zone = () => useAwsStore.getState().genericResources.route53['hosted-zones'][0]
const row = (id, name, extra = {}) => ({ id, name, region: 'us-east-1', created: '2026-01-01T00:00:00Z', status: 'available', ...extra })

function show(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes><Route path="/aws-sim/:service/:resource/:id" element={<GenericResourceDetail />} /></Routes>
    </MemoryRouter>,
  )
}

describe('generic service actions', () => {
  beforeEach(() => {
    useAwsStore.getState().resetSimulation()
    useAwsStore.setState((s) => ({
      region: 'us-east-1',
      genericResources: {
        ...s.genericResources,
        route53: { 'hosted-zones': [row('Z1', 'lab.internal', { recordSets: [] })] },
        glue: { jobs: [row('j1', 'nightly')] },
        sqs: { queues: [row('q1', 'work', { messages: 0 })] },
      },
    }))
  })
  afterEach(cleanup)

  it('saves the record the user typed and deletes it again', () => {
    show('/aws-sim/route53/hosted-zones/Z1')
    fireEvent.change(screen.getByTestId('r53-name'), { target: { value: 'app' } })
    fireEvent.change(screen.getByTestId('r53-value'), { target: { value: '10.9.8.7' } })
    fireEvent.click(screen.getByText('Save record'))
    expect(zone().recordSets).toEqual([{ name: 'app', type: 'A', value: '10.9.8.7', ttl: 300 }])
    fireEvent.click(screen.getByText('Delete record'))
    expect(zone().recordSets).toEqual([])
  })

  it('offers no fake run button for a resource it cannot run', () => {
    show('/aws-sim/glue/jobs/j1')
    expect(screen.getByTestId('aws-run-not-simulated')).toBeTruthy()
    expect(screen.queryByText('Run action')).toBeNull()
    expect(screen.queryByText('Disable / stop')).toBeNull()
  })

  it('CLI changes the same records and queues, and refuses ones that do not exist', () => {
    const cli = (...argv) => awsCli(argv, useAwsStore.getState(), {})
    const batch = JSON.stringify({ Changes: [{ Action: 'UPSERT', ResourceRecordSet: { Name: 'db.lab.internal.', Type: 'A', TTL: 60, ResourceRecords: [{ Value: '10.0.0.9' }] } }] })
    cli('route53', 'change-resource-record-sets', '--hosted-zone-id', 'Z1', '--change-batch', batch)
    expect(zone().recordSets[0].name).toBe('db')
    cli('sqs', 'send-message', '--queue-url', 'work', '--message-body', 'hi')
    expect(useAwsStore.getState().genericResources.sqs.queues[0].messages).toBe(1)
    expect(cli('sqs', 'send-message', '--queue-url', 'nope', '--message-body', 'hi')).toContain('NonExistentQueue')
  })
})
