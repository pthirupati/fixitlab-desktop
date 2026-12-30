/** Ranges of every match of `query` in the visible text under `root`. */
export function findRanges(root, query, limit = 500) {
  const needle = query.toLowerCase()
  if (!root || !needle) return []
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) => (node.parentElement?.closest('script, style, [hidden], [aria-hidden="true"], .sr-only')
      ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  })
  const ranges = []
  for (let node = walker.nextNode(); node && ranges.length < limit; node = walker.nextNode()) {
    const text = node.textContent.toLowerCase()
    for (let at = text.indexOf(needle); at >= 0 && ranges.length < limit; at = text.indexOf(needle, at + needle.length)) {
      const range = document.createRange()
      range.setStart(node, at)
      range.setEnd(node, at + needle.length)
      ranges.push(range)
    }
  }
  return ranges
}

/** Colour the matches, the current one differently, and scroll it into view. */
export function showMatches(ranges, index) {
  const registry = globalThis.CSS?.highlights
  if (registry && globalThis.Highlight) {
    registry.set('fixitlab-find', new globalThis.Highlight(...ranges))
    registry.set('fixitlab-find-current', new globalThis.Highlight(...ranges.slice(index, index + 1)))
  }
  const element = ranges[index]?.startContainer.parentElement
  element?.scrollIntoView?.({ block: 'center' })
}

export function clearMatches() {
  globalThis.CSS?.highlights?.delete('fixitlab-find')
  globalThis.CSS?.highlights?.delete('fixitlab-find-current')
}
