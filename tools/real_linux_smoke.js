// Boots the installed "linux" component in Node with the same emulator options as the window's worker.
const fs = require('fs')
const path = require('path')

const dir = process.argv[2]
const { V86 } = require(path.join(dir, 'libv86.js'))
const file = (name) => {
  const b = fs.readFileSync(path.join(dir, name))
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)
}
const started = Date.now()
const emulator = new V86({
  wasm_path: path.join(dir, 'v86.wasm'),
  bios: { buffer: file('seabios.bin') },
  vga_bios: { buffer: file('vgabios.bin') },
  bzimage: { buffer: file('vmlinuz') },
  initrd: { buffer: file('initrd') },
  cmdline: 'console=ttyS0 rdinit=/init quiet tsc=reliable mitigations=off random.trust_cpu=on',
  memory_size: 256 * 1024 * 1024,
  vga_memory_size: 2 * 1024 * 1024,
  autostart: true,
  disable_keyboard: true,
  disable_mouse: true,
  disable_speaker: true,
})
let out = ''
let asked = false
emulator.add_listener('serial0-output-byte', (byte) => {
  out += String.fromCharCode(byte)
  if (!asked && out.endsWith('# ')) {
    asked = true
    console.log(`prompt after ${Math.round((Date.now() - started) / 1000)}s`)
    emulator.serial0_send('uname -sm; cat /etc/alpine-release; echo FXL-$((6*7))\n')
  }
  if (asked && out.includes('FXL-42')) {
    console.log(out.slice(-400))
    process.exit(out.includes('Linux i686') ? 0 : 2)
  }
})
setTimeout(() => {
  console.log(out.slice(-3000) || 'no serial output')
  process.exit(1)
}, 300000)
