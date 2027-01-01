/* Runs the emulated computer of the Real Linux page away from the window's thread. Ending the worker frees all of it.
 * The files are the optional "linux" component, served by the local app. */
/* global V86 */
let emulator = null
let pending = []
let timer = null

const flush = () => {
  timer = null
  if (pending.length) postMessage({ type: 'output', bytes: Uint8Array.from(pending) })
  pending = []
}

onmessage = ({ data }) => {
  if (data.type === 'input') {
    emulator?.serial0_send(data.text)
    return
  }
  if (data.type !== 'start' || emulator) return
  const base = data.base
  importScripts(`${base}libv86.js`)
  emulator = new V86({
    wasm_path: `${base}v86.wasm`,
    bios: { url: `${base}seabios.bin` },
    vga_bios: { url: `${base}vgabios.bin` },
    bzimage: { url: `${base}vmlinuz` },
    initrd: { url: `${base}initrd` },
    cmdline: 'console=ttyS0 rdinit=/init quiet tsc=reliable mitigations=off random.trust_cpu=on',
    memory_size: 256 * 1024 * 1024,
    vga_memory_size: 2 * 1024 * 1024,
    autostart: true,
    disable_keyboard: true,
    disable_mouse: true,
    disable_speaker: true,
  })
  emulator.add_listener('serial0-output-byte', (byte) => {
    pending.push(byte)
    if (!timer) timer = setTimeout(flush, 30)
  })
  emulator.add_listener('download-error', () => postMessage({ type: 'error' }))
}
