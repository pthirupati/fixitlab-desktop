import { describe, expect, it } from 'vitest'
import { bundlePythonProject, isPythonProject } from './projectBundle'

const FILES = { 'run.py': 'import pkg.mod\n', 'pkg/__init__.py': '', 'pkg/mod.py': 'X = 1\n', 'data/a.md': '# a\n' }

describe('projectBundle', () => {
  it('recognises a project by its package folder', () => {
    expect(isPythonProject(FILES)).toBe(true)
    expect(isPythonProject({ 'solution.py': 'x = 1' })).toBe(false)
  })

  it('embeds the modules and data and ends with the entrypoint', () => {
    const source = bundlePythonProject(FILES, 'run.py')
    expect(source).toContain('_install_project(_json.loads(')
    expect(source).toContain('pkg/mod.py')
    expect(source).toContain('data/a.md')
    expect(source.endsWith('import pkg.mod\n')).toBe(true)
  })
})
