// @vitest-environment jsdom
import { describe, it, expect, beforeEach, vi } from 'vitest'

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

const callAction = vi.fn()
const getState = vi.fn()
vi.mock('../../../api/awsSim', () => ({
  awsSimApi: { callAction: (...a) => callAction(...a), getState: (...a) => getState(...a), syncAction: vi.fn(() => Promise.resolve(null)), applyAction: vi.fn() },
}))
vi.mock('../../../api/awsBridge', () => ({ notifyAwsBridge: vi.fn() }))

import { useAwsStore } from './awsStore'

const server = (extra = {}) => ({
  graded: true,
  lab: { tasks: [{ id: 'a', text: 'A', done: false }], done: 0, total: 1 },
  state: {
    instances: [{ id: 'i-lab', name: 'lab-01', region: 'us-east-1', state: 'running', statusChecks: '1/2' }],
    volumes: [{ id: 'vol-1', region: 'us-east-1', size: 20 }],
    genericResources: { lambda: { functions: [{ id: 'fn-1', name: 'f', memory: 128 }] } },
    reach_analyses: [{ id: 'nia-0001', reachable: false }], ssm_log: [{ command: 'df -h' }],
    ...extra,
  },
})

describe('graded AWS lab: the server world replaces the local seed', () => {
  beforeEach(() => {
    callAction.mockReset(); getState.mockReset()
    useAwsStore.getState().disarmLabSync()
    useAwsStore.getState().resetSimulation()
  })

  it('hydrates inventory, the task list and the evidence lists from the server state', () => {
    useAwsStore.getState()._applyServerState(server(), { force: true })
    const s = useAwsStore.getState()
    expect(s.labGraded).toBe(true)
    expect(s.labHydrated).toBe(true)
    expect(s.instances.map((i) => i.id)).toEqual(['i-lab'])
    expect(s.labBlock.total).toBe(1)
    expect(s.labExtras.reachAnalyses).toHaveLength(1)
    expect(s.labExtras.ssmLog[0].command).toBe('df -h')
    // service rows the server did not send (e.g. SNS) are kept; rows it did send replace the local ones
    expect(s.genericResources.sns).toBeTruthy()
    expect(s.genericResources.lambda.functions.map((f) => f.id)).toEqual(['fn-1'])
  })

  it('does not hydrate a non-graded session and still marks it ready', async () => {
    useAwsStore.getState().armLabSync('sid-1')
    getState.mockResolvedValue({ graded: false, state: {} })
    const graded = await useAwsStore.getState().refreshLab('academy-aws-001-learn-ec2')
    expect(graded).toBe(false)
    expect(useAwsStore.getState().labHydrated).toBe(true)
    expect(useAwsStore.getState().labGraded).toBe(false)
  })

  it('lab tools need a lab session', async () => {
    const res = await useAwsStore.getState().labCall('modify_volume', {})
    expect(res.ok).toBe(false)
    expect(callAction).not.toHaveBeenCalled()
  })

  it('lab tools call the server and hydrate from its answer; a refusal becomes a flash error', async () => {
    useAwsStore.getState().armLabSync('sid-2')
    callAction.mockResolvedValueOnce({ ok: true, data: { output: 'x', state: server({ volumes: [{ id: 'vol-1', region: 'us-east-1', size: 40 }] }) } })
    const ok = await useAwsStore.getState().labCall('modify_volume', { volume_id: 'vol-1', size: 40 })
    expect(ok.ok).toBe(true)
    expect(callAction).toHaveBeenCalledWith('sid-2', 'modify_volume', { volume_id: 'vol-1', size: 40 })
    expect(useAwsStore.getState().volumes[0].size).toBe(40)
    callAction.mockResolvedValueOnce({ ok: false, error: 'VolumeModificationRateExceeded: wait' })
    const bad = await useAwsStore.getState().labCall('modify_volume', { volume_id: 'vol-1', size: 50 })
    expect(bad.ok).toBe(false)
    expect(useAwsStore.getState().flash.some((f) => f.type === 'error' && /RateExceeded/.test(f.message))).toBe(true)
  })

  it('an optimistic local change the server refuses is replaced by the server world', async () => {
    useAwsStore.getState().armLabSync('sid-3')
    useAwsStore.getState()._applyServerState(server(), { force: true })
    getState.mockResolvedValue(server())
    callAction.mockResolvedValue({ ok: false, error: 'InvalidParameterValue: refused' })
    // local mutation: delete an ACL entry that exists only locally, then the queued sync is refused
    useAwsStore.getState()._syncAction('delete_nacl_entry', { acl_id: 'x', rule: 1 })
    await new Promise((r) => setTimeout(r, 400))
    expect(callAction).toHaveBeenCalled()
    expect(useAwsStore.getState().flash.some((f) => f.type === 'error')).toBe(true)
    expect(getState).toHaveBeenCalled()
  })

  it('modifying a DB instance sends only modify_rds (the generic transition is refused by graded labs)', async () => {
    useAwsStore.getState().armLabSync('sid-4')
    useAwsStore.getState()._applyServerState(server({ genericResources: { rds: { databases: [{ id: 'db-1', name: 'orders-db', status: 'available' }] } } }), { force: true })
    getState.mockResolvedValue(server())
    callAction.mockResolvedValue({ ok: true, data: {} })
    useAwsStore.getState().modifyDb('db-1', { storage: 30 })
    await new Promise((r) => setTimeout(r, 400))
    expect(callAction.mock.calls.map((c) => c[1])).toEqual(['modify_rds'])
  })
})
