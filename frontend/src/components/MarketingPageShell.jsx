import PageHeader from './design/PageHeader'

/**
 * Page wrapper for the catalogue pages: the same left-aligned header as every other page.
 */
export default function MarketingPageShell({
  title,
  subtitle,
  eyebrow,
  children,
  className = '',
  narrow = false,
  breadcrumbs,
}) {
  return (
    <div className={`${narrow ? 'max-w-3xl' : 'max-w-7xl'} mx-auto ${className}`}>
      {breadcrumbs}
      {(eyebrow || title) && <PageHeader eyebrow={eyebrow} title={title} subtitle={subtitle} />}
      {children}
    </div>
  )
}
