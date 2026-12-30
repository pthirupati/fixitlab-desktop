// The guest shell reads a line as bash does: quotes, redirections, pipes and lists.
import { describe, it, expect, beforeEach } from 'vitest'
import { createLinuxShell } from './linuxShell'
import { parseRedirects, shellWords, splitList, splitPipes, stripComment } from './shellSyntax'

describe('shell syntax', () => {
  it('splits only outside quotes', () => {
    expect(splitList('echo "a; b" && c || d').map((p) => [p.op, p.text])).toEqual([['', 'echo "a; b"'], ['&&', 'c'], ['||', 'd']])
    expect(splitPipes("grep 'a|b' f | wc -l")).toEqual(["grep 'a|b' f", 'wc -l'])
    expect(stripComment('echo "#1" a#b # rest')).toBe('echo "#1" a#b')
  })

  it('removes quotes and expands variables except in single quotes', () => {
    expect(shellWords(`grep "a b" 'My Dir' $HOME '$HOME' x\\ y`, { env: { HOME: '/root' } })).toEqual(['grep', 'a b', 'My Dir', '/root', '$HOME', 'x y'])
  })

  it('reads redirections', () => {
    expect(parseRedirects('cmd a>b 2>/dev/null')).toMatchObject({ command: 'cmd a', stdout: { path: 'b' }, stderr: { path: '/dev/null' } })
    expect(parseRedirects('cmd >>log 2>&1').stderr).toEqual({ path: 'log', append: true })
    expect(parseRedirects('echo "a > b"').stdout).toBeNull()
  })
})

describe('guest shell', () => {
  let shell
  const out = (line) => shell.run(line).lines.join('\n')

  beforeEach(() => {
    shell = createLinuxShell({ name: 'syntax-test', guestOS: 'Red Hat Enterprise Linux 9' })
  })

  it('keeps quoted arguments together', () => {
    out('mkdir "/tmp/My Dir"')
    expect(out('ls /tmp')).toContain('My Dir')
    out('echo "hello world" > "/tmp/My Dir/f"')
    expect(out('grep "hello world" "/tmp/My Dir/f"')).toContain('hello world')
    expect(out(`echo 'a ; b | c > d'`)).toBe('a ; b | c > d')
  })

  it('redirects errors, merges streams and runs lists with pipes', () => {
    expect(out('cat /nope 2>/dev/null')).toBe('')
    out('cat /nope >/tmp/err 2>&1')
    expect(out('cat /tmp/err')).toContain('No such file')
    out('echo one>/tmp/o; echo two >> /tmp/o')
    expect(out('cat /tmp/o | grep two && echo found # comment')).toBe('two\nfound')
    expect(out('wc -l < /tmp/o')).toContain('2')
  })

  it('expands globs', () => {
    out('touch /tmp/a.log /tmp/b.log')
    expect(out('ls /tmp/*.log')).toContain('b.log')
  })
})
