import { describe, it, expect } from 'vitest'
import { composePageSource } from './composePageSource'

describe('composePageSource', () => {
  const files = {
    'index.html': '<!-- <nav></nav> --><main>$1</main>',
    'styles.css': 'main { color: red }',
    'solution.js': 'const HARNESS = true',
  }

  it('gives the tests the current markup and styles, without HTML comments', () => {
    const source = composePageSource(files, 'solution.js')
    // eslint-disable-next-line no-new-func
    const [html, css, js] = new Function(`${source}\nreturn [PAGE_HTML, PAGE_CSS, PAGE_JS]`)()
    expect(html).toBe('<main>$1</main>')
    expect(css).toBe('main { color: red }')
    expect(js).toBe('')
    expect(source.trim().endsWith('const HARNESS = true')).toBe(true)
  })

  it('drops CSS comments too: a commented-out rule styles nothing', () => {
    const source = composePageSource({ 'styles.css': 'p {} /* .card { display: grid } */ /* open' }, 'solution.js')
    // eslint-disable-next-line no-new-func
    expect(new Function(`${source}\nreturn PAGE_CSS`)()).toBe('p {}  ')
  })
})
