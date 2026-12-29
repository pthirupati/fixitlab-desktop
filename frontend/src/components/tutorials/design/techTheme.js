import { TECH } from './techData'

/** Topic names (as the catalogue spells them) that share or rename an entry. */
const ALIASES = {
  'rhel-linux': 'rhel', 'bare-metal': 'baremetal', elk: 'logging', loki: 'logging', tempo: 'tracing', jaeger: 'tracing',
  monitoring: 'prometheus', vyos: 'router', pfsense: 'router', mikrotik: 'router', cybersecurity: 'security', siem: 'soc',
  'ai-infrastructure': 'aiinfra', 'ai-engineering': 'aieng', ai: 'aieng', 'ai-agents': 'agents',
  'prompt-engineering': 'prompt', 'data-science': 'datascience', 'node-js': 'nodejs', 'express-js': 'express', 'next-js': 'nextjs',
}

export const topicSlug = (topic) => String(topic || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

const GENERIC = {
  hue: 220, icon: 'layers', tagline: 'Learn it, practise it, then prove it.',
  layers: [['Practice', 'hands-on labs'], ['Operations', 'troubleshooting'], ['Concepts', 'how it works'], ['Foundations', 'what it is for']],
  flowTitle: 'How to work through this topic',
  steps: [['Read', 'Start with the overview and key concepts.'], ['Practise', 'Run the walkthrough on a lab machine.'], ['Break and fix', 'Work through the common pitfalls.'], ['Prove it', 'Pass the quiz and the matching lab.']],
}

export function techFor(topic) {
  const slug = topicSlug(topic)
  const key = ALIASES[slug] || slug
  return { key: TECH[key] ? key : 'generic', label: topic || 'Technology', ...(TECH[key] || GENERIC) }
}

function hslToRgb(h, s, l) {
  const a = s * Math.min(l, 1 - l)
  const f = (n) => {
    const k = (n + h / 30) % 12
    return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))))
  }
  return [f(0), f(8), f(4)]
}

export function contrast(a, b) {
  const lum = (rgb) => {
    const [r, g, bl] = rgb.map((v) => {
      const c = v / 255
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl
  }
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** The lightest dark-theme / darkest-needed light-theme shade of a hue that reads as text. */
export function accentRgb(hue, theme) {
  const dark = theme !== 'light'
  const against = dark ? [27, 30, 48] : [233, 238, 245]
  let l = dark ? 0.66 : 0.38
  let rgb = hslToRgb(hue, dark ? 0.85 : 0.82, l)
  while (contrast(rgb, against) < 4.8 && l > 0.1 && l < 0.95) {
    l += dark ? 0.02 : -0.02
    rgb = hslToRgb(hue, dark ? 0.85 : 0.82, l)
  }
  return rgb
}

/** CSS variables for one technology; `.tech-scope` picks the pair that matches the theme. */
export function accentVars(topic) {
  const { hue } = techFor(topic)
  const second = (hue + 48) % 360
  return {
    '--tech-d': accentRgb(hue, 'dark').join(' '),
    '--tech-l': accentRgb(hue, 'light').join(' '),
    '--tech2-d': accentRgb(second, 'dark').join(' '),
    '--tech2-l': accentRgb(second, 'light').join(' '),
  }
}
