import { describe, it, expect, vi } from 'vitest'

const post = vi.fn().mockResolvedValue({ data: { order: 3, value: 'up' } })
const del = vi.fn().mockResolvedValue({ data: { order: 3, value: '' } })
vi.mock('./client', () => ({ default: { post: (...a) => post(...a), delete: (...a) => del(...a), get: vi.fn() } }))

const { labApi } = await import('./labs')

describe('labApi.rateHint', () => {
  it('POSTs the vote to the hint feedback endpoint', async () => {
    expect(await labApi.rateHint('abc', 3, 'up')).toEqual({ order: 3, value: 'up' })
    expect(post).toHaveBeenCalledWith('/labs/abc/hints/3/feedback/', { value: 'up' })
  })
  it('DELETEs to retract', async () => {
    await labApi.rateHint('abc', 3, '')
    expect(del).toHaveBeenCalledWith('/labs/abc/hints/3/feedback/')
  })
})
