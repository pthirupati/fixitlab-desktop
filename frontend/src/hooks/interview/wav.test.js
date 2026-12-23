import { describe, it, expect } from 'vitest'
import { encodeWav } from './wav'

const bytes = async (blob) => new DataView(await blob.arrayBuffer())

describe('encodeWav', () => {
  it('writes a 16 kHz mono PCM16 header and clips samples', async () => {
    const view = await bytes(encodeWav(new Float32Array([0, 1, -1, 2])))
    expect(view.byteLength).toBe(44 + 8)
    expect(String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3))).toBe('RIFF')
    expect(view.getUint16(22, true)).toBe(1)
    expect(view.getUint32(24, true)).toBe(16000)
    expect([44, 46, 48, 50].map((at) => view.getInt16(at, true))).toEqual([0, 32767, -32768, 32767])
  })
})
