import { useEffect, useId, useRef, useState } from 'react'
import { accentRgb, techFor } from './design/techTheme'
import './design/tutorialDesign.css'

const currentTheme = () => (document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark')

/** Mermaid colours for the app theme, tinted with the technology's accent. */
function themeVariables(theme, topic) {
  const [r, g, b] = accentRgb(techFor(topic).hue, theme)
  const hex = (rgb) => `#${rgb.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('')}`
  const base = theme === 'light' ? [255, 255, 255] : [16, 19, 36]
  const tint = hex([r, g, b].map((v, i) => v * 0.14 + base[i] * 0.86))
  const accent = hex([r, g, b])
  const text = theme === 'light' ? '#0f172a' : '#e6edf7'
  return {
    darkMode: theme !== 'light', background: hex(base), primaryColor: tint, primaryBorderColor: accent, primaryTextColor: text,
    secondaryColor: tint, tertiaryColor: hex(base), lineColor: accent, textColor: text,
    actorBkg: tint, actorBorder: accent, actorTextColor: text, signalColor: accent, signalTextColor: text,
    noteBkgColor: tint, noteTextColor: text, noteBorderColor: accent,
  }
}

/** Render Mermaid diagrams client-side (offline after bundle load). */
/** A wide chart scrolls sideways instead of shrinking its labels below about 12px. */
function keepReadable(host) {
  const drawing = host.querySelector('svg')
  const natural = parseFloat(drawing?.style.maxWidth)
  if (!natural || !host.clientWidth || natural * 0.75 <= host.clientWidth) return
  drawing.style.minWidth = `${Math.round(natural * 0.75)}px`
  host.tabIndex = 0 // so the keyboard can scroll it
}

export default function TutorialMermaid({ chart, topic }) {
  const id = useId().replace(/:/g, '')
  const hostRef = useRef(null)
  const [error, setError] = useState('')
  const [theme, setTheme] = useState(currentTheme)

  useEffect(() => {
    const watch = new MutationObserver(() => setTheme(currentTheme()))
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => watch.disconnect()
  }, [])

  useEffect(() => {
    let cancelled = false
    const run = async () => {
      if (!chart?.trim() || !hostRef.current) return
      try {
        const mermaid = (await import('mermaid')).default
        mermaid.initialize({
          startOnLoad: false,
          theme: 'base',
          themeVariables: themeVariables(theme, topic),
          securityLevel: 'strict',
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
        })
        const { svg } = await mermaid.render(`mmd-${id}-${theme}`, chart.trim())
        if (!cancelled && hostRef.current) {
          hostRef.current.innerHTML = svg
          keepReadable(hostRef.current)
          setError('')
        }
      } catch (e) {
        if (!cancelled) setError(e?.message || 'Could not render diagram')
      }
    }
    run()
    return () => { cancelled = true }
  }, [chart, id, theme, topic])

  if (error) {
    return (
      <figure className="tutorial-diagram tutorial-diagram-fallback">
        <pre className="tutorial-code-pre text-xs">{chart}</pre>
        <figcaption className="tutorial-code-caption">Diagram (source)</figcaption>
      </figure>
    )
  }

  return (
    <figure className="tutorial-diagram">
      <div ref={hostRef} className="tutorial-mermaid-host overflow-x-auto" role="img" aria-label="Architecture diagram" />
    </figure>
  )
}
