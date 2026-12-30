import { describe, it, expect, afterEach } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { deleteWordBefore, onConsoleKey } from './consoleKeys'

afterEach(cleanup)

function Line({ label = 'Terminal command', platform = 'Win32' }) {
  const [value, setValue] = useState('systemctl restart nginx')
  return (
    <input aria-label={label} value={value} onChange={(e) => setValue(e.target.value)}
      onKeyDown={(e) => onConsoleKey(e.nativeEvent, platform)} />
  )
}

const press = (key, element) => fireEvent.keyDown(element, { key, ctrlKey: true })

describe('console keys', () => {
  it('deletes the word before the caret', () => {
    expect(deleteWordBefore('ls -l /var/log', 14)).toEqual({ value: 'ls -l ', caret: 6 })
    expect(deleteWordBefore('cat a b', 5)).toEqual({ value: 'cat  b', caret: 4 })
  })

  it('keeps Ctrl+R from reloading and turns Ctrl+W into delete word in a command line', () => {
    render(<Line />)
    const input = screen.getByLabelText('Terminal command')
    expect(press('r', input)).toBe(false) // false: the default action was prevented
    input.setSelectionRange(input.value.length, input.value.length)
    expect(press('w', input)).toBe(false)
    expect(input.value).toBe('systemctl restart ')
  })

  it('leaves other inputs and macOS alone', () => {
    render(<><Line label="Search" /><Line platform="MacIntel" /></>)
    expect(press('w', screen.getByLabelText('Search'))).toBe(true)
    expect(press('r', screen.getByLabelText('Terminal command'))).toBe(true)
  })
})
