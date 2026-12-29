import { ArrowDown } from 'lucide-react'
import { accentVars, techFor } from './techTheme'
import './tutorialDesign.css'

/** The same layers as the 3D stack, as readable text that reflows on any width. */
export default function ArchitectureDiagram({ topic }) {
  const tech = techFor(topic)
  return (
    <section className="td-panel tech-scope" style={accentVars(topic)} aria-label={`${tech.label}: how it fits together`}>
      <h2 className="td-panel-title">How it fits together</h2>
      <ol className="td-layers">
        {tech.layers.map(([name, detail], i) => (
          <li key={name}>
            <div className="td-layer" style={{ '--i': i }}>
              <span className="td-layer-name">{name}</span>
              <span className="td-layer-detail">{detail}</span>
            </div>
            {i < tech.layers.length - 1 && <ArrowDown size={14} className="td-layer-arrow" aria-hidden="true" />}
          </li>
        ))}
      </ol>
    </section>
  )
}
