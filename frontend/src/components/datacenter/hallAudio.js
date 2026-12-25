// Procedural sound for the walkable hall (Web Audio, no assets): room ambience, alarms, footsteps,
// door, lift, plug clicks and reward chimes. Silent until the first user gesture and when muted.

const BED = { // noise level, filter frequency, hum level per area
  entrance: [0.012, 500, 0], reception: [0.01, 260, 0], corridor: [0.03, 300, 0.01], noc: [0.022, 280, 0.004],
  hall: [0.16, 760, 0.05], hot: [0.24, 1100, 0.07], network: [0.15, 900, 0.045], store: [0.02, 300, 0.004],
  dock: [0.03, 240, 0], staging: [0.035, 420, 0.01], power: [0.05, 200, 0.09], cooling: [0.16, 340, 0.08],
  stairs: [0.025, 300, 0.006], lift: [0.04, 180, 0.03],
}

export function createHallAudio(AudioContextImpl = globalThis.AudioContext || globalThis.webkitAudioContext) {
  let ctx = null
  let master = null
  let noise = null
  let bed = null
  let muted = false
  let area = 'entrance'
  let servers = { load: 0.6, whine: 0, pan: 0 }
  let fan = null

  const tone = (freq, at, len, level = 0.12, type = 'sine') => {
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = type
    osc.frequency.value = freq
    const t = ctx.currentTime + at
    gain.gain.setValueAtTime(0.0001, t)
    gain.gain.exponentialRampToValueAtTime(level, t + 0.012)
    gain.gain.exponentialRampToValueAtTime(0.0001, t + len)
    osc.connect(gain)
    gain.connect(master)
    osc.start(t)
    osc.stop(t + len + 0.02)
  }

  const burst = (freq, len, level, q = 1) => {
    const src = ctx.createBufferSource()
    const filter = ctx.createBiquadFilter()
    const gain = ctx.createGain()
    src.buffer = noise
    filter.type = 'bandpass'
    filter.frequency.value = freq
    filter.Q.value = q
    const t = ctx.currentTime
    gain.gain.setValueAtTime(level, t)
    gain.gain.exponentialRampToValueAtTime(0.0001, t + len)
    src.connect(filter)
    filter.connect(gain)
    gain.connect(master)
    src.start(t, Math.random() * 0.5, len + 0.05)
  }

  const applyBed = () => {
    if (!bed) return
    const [level, freq, hum] = BED[area] || BED.corridor
    // Among the racks the roar follows how hard the machines are working.
    const busy = ['hall', 'hot', 'network'].includes(area)
    bed.gain.gain.setTargetAtTime(busy ? level * (0.25 + 0.75 * servers.load) : level, ctx.currentTime, 0.4)
    bed.filter.frequency.setTargetAtTime(busy ? freq * (0.7 + 0.3 * servers.load) : freq, ctx.currentTime, 0.4)
    if (fan) {
      fan.gain.gain.setTargetAtTime(busy ? servers.whine : 0, ctx.currentTime, 0.2)
      fan.pan?.pan.setTargetAtTime(servers.pan, ctx.currentTime, 0.1)
    }
    bed.hum.gain.setTargetAtTime(hum, ctx.currentTime, 0.4)
  }

  const start = () => {
    if (!AudioContextImpl) return
    if (ctx) {
      if (ctx.state === 'suspended') ctx.resume?.()
      return
    }
    ctx = new AudioContextImpl()
    master = ctx.createGain()
    master.gain.value = muted ? 0 : 0.7
    master.connect(ctx.destination)
    noise = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate)
    const data = noise.getChannelData(0)
    for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1
    const src = ctx.createBufferSource()
    const filter = ctx.createBiquadFilter()
    const gain = ctx.createGain()
    src.buffer = noise
    src.loop = true
    filter.type = 'bandpass'
    filter.Q.value = 0.5
    gain.gain.value = 0
    src.connect(filter)
    filter.connect(gain)
    gain.connect(master)
    src.start()
    const osc = ctx.createOscillator()
    const hum = ctx.createGain()
    osc.type = 'triangle'
    osc.frequency.value = 112
    hum.gain.value = 0
    osc.connect(hum)
    hum.connect(master)
    osc.start()
    bed = { gain, filter, hum }
    // A failing fan: a rough tone placed left or right of the listener.
    const whine = ctx.createOscillator()
    const whineGain = ctx.createGain()
    const pan = ctx.createStereoPanner?.()
    whine.type = 'sawtooth'
    whine.frequency.value = 1370
    whineGain.gain.value = 0
    whine.connect(whineGain)
    whineGain.connect(pan || master)
    pan?.connect(master)
    whine.start()
    fan = { gain: whineGain, pan }
    applyBed()
  }

  const SOUNDS = {
    critical: () => { tone(880, 0, 0.18, 0.14, 'square'); tone(660, 0.22, 0.18, 0.14, 'square'); tone(880, 0.44, 0.18, 0.14, 'square') },
    warning: () => tone(740, 0, 0.25, 0.08, 'square'),
    ack: () => tone(520, 0, 0.1, 0.08),
    click: () => burst(2600, 0.05, 0.35, 3),
    step: () => burst(170 + Math.random() * 90, 0.09, 0.22, 1.4),
    door: () => { burst(500, 0.55, 0.12, 0.6); tone(180, 0, 0.3, 0.04) },
    denied: () => { tone(220, 0, 0.14, 0.12, 'sawtooth'); tone(180, 0.18, 0.2, 0.12, 'sawtooth') },
    badge: () => { tone(988, 0, 0.09); tone(1319, 0.1, 0.16) },
    lift: () => { tone(784, 0, 0.5, 0.1); tone(622, 0.18, 0.7, 0.09) },
    fix: () => { tone(1047, 0, 0.09, 0.1, 'triangle'); tone(1568, 0.08, 0.2, 0.1, 'triangle') }, // coin
    ticket: () => [523, 659, 784, 1047, 1319].forEach((f, i) => tone(f, i * 0.09, 0.28, 0.11, 'triangle')),
    beep: () => tone(1760, 0, 0.07, 0.06, 'square'),
  }

  return {
    start,
    play(name) { if (ctx && !muted) SOUNDS[name]?.() },
    setArea(next) { if (next !== area) { area = next; applyBed() } },
    setServers(next) { servers = next; applyBed() },
    setMuted(value) {
      muted = value
      if (master) master.gain.setTargetAtTime(value ? 0 : 0.7, ctx.currentTime, 0.05)
    },
    close() {
      ctx?.close?.()
      ctx = null
      bed = null
      fan = null
    },
  }
}

/** How loud the room is and where a failed fan sits relative to the listener. */
export function serverSound(hall, pose, position) {
  const watts = hall.devices.reduce((n, d) => n + (d.watts || 0), 0)
  const load = Math.min(1, watts / 45000)
  const broken = hall.devices.find((d) => d.power === 'on' && d.parts.some((p) => p.kind === 'fan' && (!p.present || p.health !== 'ok')))
  if (!broken || !pose) return { load, whine: 0, pan: 0 }
  const [x, , z] = position(broken)
  const dx = x - pose.x
  const dz = z - pose.z
  const distance = Math.max(1, Math.hypot(dx, dz))
  // Yaw 0 looks towards -z, so the listener's right hand points along (cos, -sin).
  const pan = Math.max(-1, Math.min(1, (dx * Math.cos(pose.yaw) - dz * Math.sin(pose.yaw)) / distance))
  return { load, whine: Math.min(0.02, 0.04 / distance), pan }
}
