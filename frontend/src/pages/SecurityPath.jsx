import { Link } from 'react-router-dom'
import { ShieldCheck } from 'lucide-react'

// In the order to take them: see the network, read its traffic, harden hosts, detect, then respond and test.
export const SECURITY_PATH = [
  ['nmap', 'Find what is exposed'],
  ['wireshark', 'Read the traffic'],
  ['security', 'Harden systems'],
  ['soc', 'Detect and triage'],
  ['cybersecurity', 'Respond and test on the cyber range'],
]

export default function SecurityPath({ technologies }) {
  const steps = SECURITY_PATH
    .map(([slug, step]) => ({ step, tech: technologies.find((t) => t.slug === slug && !t.coming_soon) }))
    .filter((s) => s.tech)
  if (!steps.length) return null
  return (
    <section aria-labelledby="security-path" className="rounded-[18px] p-6 border border-white/[0.08]">
      <h2 id="security-path" className="font-display font-bold text-lg text-white m-0 flex items-center gap-2">
        <ShieldCheck size={18} /> Security path
      </h2>
      <ol className="mt-3 mb-0 pl-5 space-y-1 text-sm text-surface-300">
        {steps.map(({ step, tech }) => (
          <li key={tech.slug}>
            <Link to={`/technologies/${tech.slug}`} className="text-white hover:text-accent-cyan">{tech.name}</Link> — {step}
          </li>
        ))}
      </ol>
    </section>
  )
}
