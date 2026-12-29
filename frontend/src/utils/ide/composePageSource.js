/**
 * The JavaScript the server grades for an HTML/CSS lab, built the same way as
 * backend/apps/labs/code_exec.py compose_user_code_from_files, so that Run in the
 * browser and Check Solution on the server test the same thing.
 */
const HARNESS = new Set(['solution.js', 'check.js', 'test.js', 'grader.js'])

export function composePageSource(files = {}, entrypoint = '') {
  const entries = Object.entries(files).filter(([, content]) => typeof content === 'string')
  const html = []
  const css = []
  const js = []
  for (const [path, content] of entries) {
    const low = path.toLowerCase()
    if (/\.html?$/.test(low)) html.push(content.replace(/<!--[\s\S]*?-->/g, ''))
    else if (low.endsWith('.css')) css.push(content.replace(/\/\*[\s\S]*?(\*\/|$)/g, ''))
    else if (/\.(js|mjs|cjs)$/.test(low) && !HARNESS.has(low.split('/').pop())) js.push(content)
  }
  const parts = []
  if (html.length || css.length) {
    parts.push(`const PAGE_HTML = ${JSON.stringify(html.join(''))};`)
    parts.push(`const PAGE_CSS = ${JSON.stringify(css.join(''))};`)
    parts.push(`const PAGE_JS = ${JSON.stringify(js.join(''))};`)
  }
  const isMarkup = (p) => /\.(html?|css)$/i.test(p)
  for (const [path, content] of entries) {
    if (path !== entrypoint && !isMarkup(path)) parts.push(content)
  }
  if (entrypoint && typeof files[entrypoint] === 'string' && !isMarkup(entrypoint)) parts.push(files[entrypoint])
  return parts.join('\n\n')
}
