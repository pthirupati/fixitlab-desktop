import { PageHeader } from '../../components/design'
import { usePageTitle } from '../../hooks/usePageTitle'

export default function InfoPage({ title, subtitle, children }) {
  usePageTitle(title, subtitle)
  return (
    <div className="max-w-3xl mx-auto flex flex-col gap-5 animate-fade-in">
      <PageHeader eyebrow="FixItLab Desktop" title={title} subtitle={subtitle} />
      {children}
    </div>
  )
}

export function Card({ title, children }) {
  return (
    <section className="glass-card rounded-2xl p-5">
      {title && <h2 className="text-lg font-semibold text-white mt-0 mb-2">{title}</h2>}
      <div className="text-sm text-surface-300 space-y-2 [&_p]:m-0 [&_ul]:m-0 [&_ul]:pl-5 [&_a]:text-accent-cyan [&_a]:underline">
        {children}
      </div>
    </section>
  )
}

export function Email({ address, subject }) {
  const href = `mailto:${address}${subject ? `?subject=${encodeURIComponent(subject)}` : ''}`
  return <a href={href} target="_blank" rel="noreferrer">{address}</a>
}
