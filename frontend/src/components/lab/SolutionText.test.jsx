import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import SolutionText from './SolutionText'

describe('SolutionText', () => {
  it('shows fenced commands as code and the rest as prose', () => {
    const { container } = render(<SolutionText text={'Why it broke.\n\nCommands:\n```\nsystemctl restart sshd\nchmod 700 /home/a\n```\n\nCommon mistakes'} />)
    expect(container.querySelectorAll('pre')).toHaveLength(1)
    expect(container.querySelector('pre').textContent).toBe('systemctl restart sshd\nchmod 700 /home/a')
    expect([...container.querySelectorAll('p')].map((p) => p.textContent)).toEqual(['Why it broke.\n\nCommands:', 'Common mistakes'])
  })

  it('leaves plain text as it is', () => {
    const { container } = render(<SolutionText text="Restart the service." />)
    expect(container.querySelector('pre')).toBeNull()
    expect(container.textContent).toBe('Restart the service.')
  })
})
