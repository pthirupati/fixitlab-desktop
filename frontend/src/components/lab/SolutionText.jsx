// A revealed solution: prose, with each ``` fenced block of commands shown as code that can be selected and copied.
export default function SolutionText({ text, className = 'text-sm text-surface-300 leading-relaxed' }) {
  const parts = String(text || '').split(/^```\n([\s\S]*?)\n```$/m)
  return (
    <div className="space-y-2">
      {parts.map((part, i) => {
        if (i % 2 === 1) {
          return (
            <pre
              key={i}
              // A block that scrolls sideways has to be reachable from the keyboard.
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
              tabIndex={0}
              aria-label="Commands"
              className="text-xs text-surface-200 bg-surface-950 border border-surface-800 rounded p-3 overflow-x-auto select-text"
            >
              <code>{part}</code>
            </pre>
          )
        }
        const prose = part.replace(/^\n+|\n+$/g, '')
        return prose ? <p key={i} className={`${className} whitespace-pre-wrap`}>{prose}</p> : null
      })}
    </div>
  )
}
