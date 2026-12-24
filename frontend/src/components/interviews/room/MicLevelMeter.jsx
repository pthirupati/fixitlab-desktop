import { useEffect, useRef, useState } from 'react'
import { describeVoiceFailure } from '../../../hooks/interview/voiceFailure'
import './room.css'

/**
 * Live microphone level meter. The analyser loop writes class names straight to
 * the bar elements; React state is only touched when the "no sound" hint flips,
 * so this never re-renders its parent at animation-frame rate (the previous
 * room did setMicLevel() 60 times a second).
 */
export default function MicLevelMeter({ stream, active = true, bars = 8, label = 'Microphone level', quietHintMs = 6000 }) {
  const barRefs = useRef([])
  const [silent, setSilent] = useState(false)
  const [noSignal, setNoSignal] = useState(false)

  useEffect(() => {
    setSilent(false)
    setNoSignal(false)
    const hasTrack = !!stream?.getAudioTracks?.().length
    if (!active || !hasTrack) {
      barRefs.current.forEach((el) => { if (el) el.className = '' })
      return undefined
    }
    let ctx
    let raf = 0
    let lit = -1
    let loudAt = performance.now()
    let silentNow = false
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext
      if (!Ctx) return undefined
      ctx = new Ctx()
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 256
      ctx.createMediaStreamSource(stream).connect(analyser)
      const data = new Uint8Array(analyser.frequencyBinCount)
      const samples = analyser.getFloatTimeDomainData ? new Float32Array(analyser.fftSize) : null
      let signalAt = performance.now()
      let deadNow = false
      const tick = () => {
        analyser.getByteFrequencyData(data)
        let sum = 0
        for (let i = 0; i < data.length; i += 1) sum += data[i]
        const level = Math.min(1, sum / data.length / 80)
        const count = Math.round(level * bars)
        if (count !== lit) {
          lit = count
          barRefs.current.forEach((el, i) => {
            if (!el) return
            el.className = i < count ? (i < bars * 0.6 ? 'on-ok' : i < bars * 0.85 ? 'on-warm' : 'on-hot') : ''
          })
        }
        const now = performance.now()
        // Any real microphone has some noise; exact zeros mean nothing is being delivered.
        if (samples) {
          analyser.getFloatTimeDomainData(samples)
          if (samples.some((v) => v !== 0)) signalAt = now
        }
        const dead = !!samples && now - signalAt > 4000
        if (dead !== deadNow) { deadNow = dead; setNoSignal(dead) }
        if (level > 0.03) loudAt = now
        const quiet = now - loudAt > quietHintMs
        if (quiet !== silentNow) { silentNow = quiet; setSilent(quiet) }
        raf = requestAnimationFrame(tick)
      }
      raf = requestAnimationFrame(tick)
    } catch { /* no AudioContext: the meter just stays empty */ }
    return () => {
      cancelAnimationFrame(raf)
      try { ctx?.close() } catch { /* already closed */ }
    }
  }, [stream, active, bars, quietHintMs])

  return (
    <div>
      <div className="rm-meter" role="img" aria-label={label}>
        {Array.from({ length: bars }, (_, i) => (
          <i key={i} ref={(el) => { barRefs.current[i] = el }} style={{ height: `${50 + i * (50 / bars)}%` }} />
        ))}
      </div>
      <p className="text-[10px] mt-1 min-h-[1rem] text-amber-300" role="status">
        {noSignal ? describeVoiceFailure({ reason: 'no_signal' }).message
          : silent ? 'No sound from this microphone yet. Speak, or pick another microphone.' : ''}
      </p>
    </div>
  )
}
