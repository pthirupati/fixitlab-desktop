import { describe, expect, it } from 'vitest'
import { isEchoOfLine } from './echo'

const LINE = 'A pod keeps restarting. What do you check, and in what order?'

describe('isEchoOfLine', () => {
  it('spots the end of the question coming back through the speakers', () => {
    expect(isEchoOfLine('in what order.', LINE)).toBe(true)
    expect(isEchoOfLine('and in what order', LINE)).toBe(true)
  })
  it('keeps real answers, including ones that reuse the question\'s words', () => {
    expect(isEchoOfLine('I would check the logs in order', LINE)).toBe(false)
    expect(isEchoOfLine('the pod', LINE)).toBe(false)
    expect(isEchoOfLine('yes', 'Shall we say yes')).toBe(false)
    expect(isEchoOfLine('', LINE)).toBe(false)
  })
})
