/** A page whose data did not arrive: say so, rather than look empty. */
export default function LoadFailed({ what, onRetry }) {
  return (
    <div role="alert" className="glass-card p-8 text-center">
      <p className="text-sm text-surface-300 mb-4">{what} could not be loaded. Nothing has been lost.</p>
      <button type="button" className="btn-primary text-sm" onClick={onRetry}>Try again</button>
    </div>
  )
}
