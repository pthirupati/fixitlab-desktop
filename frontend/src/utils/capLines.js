/**
 * The on-screen consoles keep their output in React state and render every entry, so an
 * uncapped list makes each keypress slower and the heap bigger for as long as the lab is open.
 */
export const MAX_OUTPUT_LINES = 1000

export function capLines(lines, max = MAX_OUTPUT_LINES) {
  return lines.length > max ? lines.slice(-max) : lines
}
