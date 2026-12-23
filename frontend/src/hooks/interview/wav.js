// The desktop engine transcribes plain 16 kHz mono WAV. MediaRecorder gives webm/opus,
// so decode it here (the browser can always read what it recorded) before uploading.

export const STT_SAMPLE_RATE = 16000

/** Float samples in [-1, 1] -> a 16-bit PCM mono WAV Blob. */
export function encodeWav(samples, sampleRate = STT_SAMPLE_RATE) {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2))
  const ascii = (at, text) => { for (let i = 0; i < text.length; i += 1) view.setUint8(at + i, text.charCodeAt(i)) }
  ascii(0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true)
  ascii(8, 'WAVE')
  ascii(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)              // PCM
  view.setUint16(22, 1, true)              // mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  ascii(36, 'data')
  view.setUint32(40, samples.length * 2, true)
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(44 + i * 2, Math.round(s < 0 ? s * 0x8000 : s * 0x7fff), true)
  }
  return new Blob([view.buffer], { type: 'audio/wav' })
}

/** Any audio Blob the browser can decode -> 16 kHz mono WAV Blob. */
export async function toWav16k(blob) {
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext
  // decodeAudioData resamples to the context's rate.
  const ctx = new Offline(1, 1, STT_SAMPLE_RATE)
  const audio = await ctx.decodeAudioData(await blob.arrayBuffer())
  const mono = new Float32Array(audio.length)
  for (let c = 0; c < audio.numberOfChannels; c += 1) {
    const data = audio.getChannelData(c)
    for (let i = 0; i < mono.length; i += 1) mono[i] += data[i] / audio.numberOfChannels
  }
  return encodeWav(mono, audio.sampleRate)
}
