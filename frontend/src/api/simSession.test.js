import { describe, it, expect, vi, beforeEach } from 'vitest'

const get = vi.fn()
const post = vi.fn()
vi.mock('./client', () => ({ default: { get: (...a) => get(...a), post: (...a) => post(...a) } }))

import { nmapApi } from './nmap'
import { wiresharkApi } from './wireshark'

const reject = (status, data) => Object.assign(new Error('http'), { response: { status, data } })

describe.each([['nmap', nmapApi], ['wireshark', wiresharkApi]])('%s console session calls', (name, api) => {
  beforeEach(() => { get.mockReset(); post.mockReset() })

  it('reports an ended session instead of calling a demo endpoint that does not exist', async () => {
    post.mockRejectedValue(reject(400, { error: 'Lab session not running' }))
    const res = await api.action('s1', 'reset')
    expect(res).toMatchObject({ ok: false, error: expect.stringContaining('no longer running') })
    expect(post).toHaveBeenCalledTimes(1)
    expect(post.mock.calls[0][0]).toBe(`/vmware/${name}/sessions/s1/action/`)
  })

  it('passes an engine refusal through', async () => {
    post.mockRejectedValue(reject(400, { ok: false, error: 'Bad filter' }))
    await expect(api.action('s1', 'x')).resolves.toMatchObject({ ok: false, error: 'Bad filter' })
  })

  it('does not fall back when the state cannot be read', async () => {
    get.mockRejectedValue(reject(404, {}))
    await expect(api.getState('s1')).rejects.toBeTruthy()
    expect(get).toHaveBeenCalledTimes(1)
  })
})
