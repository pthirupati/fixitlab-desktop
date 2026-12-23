/** Panel/card wrapper — the platform's FixitPanel. */
export default function Panel({ children, hero = false, className = '', padding = 'p-6' }) {
  return <div className={`${hero ? 'fx-hero-panel' : 'fx-panel'} ${padding} ${className}`}>{children}</div>
}
