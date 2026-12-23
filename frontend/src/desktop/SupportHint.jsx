import { SUPPORT_EMAIL, mailtoUrl } from './support'

/** One line for error screens. Plain links: it must work when the app itself is broken. */
export default function SupportHint({ context }) {
  return (
    <p className="text-xs text-surface-400 m-0">
      Still stuck? Email{' '}
      <a className="text-accent-cyan underline" target="_blank" rel="noreferrer"
        href={mailtoUrl(SUPPORT_EMAIL, `FixItLab Desktop: ${context}`)}>{SUPPORT_EMAIL}</a>
      {' '}or open <a className="text-accent-cyan underline" href="/support">Support</a>.
    </p>
  )
}
