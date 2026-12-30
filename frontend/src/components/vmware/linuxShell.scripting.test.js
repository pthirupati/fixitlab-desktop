// `$( )`, arithmetic and loops in the guest shell; what bash has and this shell lacks is said, not faked.
import { describe, it, expect, beforeEach } from 'vitest'
import { createLinuxShell, purgeGuestStateForLab } from './linuxShell'
import { arithmetic, groupLoops, shellWords, splitList, splitPipes } from './shellSyntax'

describe('shell syntax: substitution and loops', () => {
  it('keeps a substitution whole when splitting a line', () => {
    expect(splitList('a=$(echo 1; echo 2) && b').map((p) => p.text)).toEqual(['a=$(echo 1; echo 2)', 'b'])
    expect(splitPipes('echo "$(cat f | wc -l)" `x | y`')).toEqual(['echo "$(cat f | wc -l)" `x | y`'])
  })

  it('splits unquoted output into words but not quoted or assigned output', () => {
    const substitute = () => 'one two'
    expect(shellWords('ls a$(x)b', { substitute })).toEqual(['ls', 'aone', 'twob'])
    expect(shellWords('ls "$(x)"', { substitute })).toEqual(['ls', 'one two'])
    expect(shellWords('v=$(x)', { substitute })).toEqual(['v=one two'])
    expect(shellWords("echo '$(x)'", { substitute })).toEqual(['echo', '$(x)'])
    expect(shellWords('echo $(x)')).toEqual(['echo', '$(x)'])
  })

  it('does whole-number arithmetic', () => {
    expect(arithmetic('i * (2 + 3) % 7', { i: '4' })).toBe(6)
    expect(() => arithmetic('1/0')).toThrow(/division by 0/)
    expect(() => arithmetic('2 +')).toThrow(/syntax error/)
  })

  it('refuses an unfinished loop and names what it does not support', () => {
    expect(() => groupLoops(splitList('for x in a; do echo $x'))).toThrow(/unexpected end of file/)
    expect(() => groupLoops(splitList('if true; then echo; fi'))).toThrow(/not available/)
  })
})

describe('guest shell: substitution and loops', () => {
  let shell
  const out = (line) => shell.run(line).lines.join('\n')

  beforeEach(() => {
    purgeGuestStateForLab('scripting')
    shell = createLinuxShell({ name: 'script-test', guest_os: 'Red Hat Enterprise Linux 9' }, { labSessionId: 'scripting' })
  })

  it('substitutes command output, in a subshell', () => {
    out('echo web01 > /tmp/name')
    expect(out('echo "host: $(cat /tmp/name)"')).toBe('host: web01')
    expect(out('echo `cat /tmp/name`')).toBe('web01')
    expect(out('x=$(cd /etc; pwd); echo $x; pwd')).toBe('/etc\n/root')
    expect(out('echo [$(cat /nope)]')).toContain('No such file')
  })

  it('runs for loops over words, substitutions and globs, with pipes and redirects', () => {
    expect(out('for h in web01 web02; do echo "ping $h"; done')).toBe('ping web01\nping web02')
    expect(out('for i in $(seq 2 4); do echo n$i; done | grep n3')).toBe('n3')
    out('touch /tmp/a.log /tmp/b.log')
    out('for f in /tmp/*.log; do echo $f; done > /tmp/list')
    expect(out('cat /tmp/list')).toBe('/tmp/a.log\n/tmp/b.log')
    out('for i in 1 2; do echo $i > /tmp/n$i; done')
    expect(out('cat /tmp/n2')).toBe('2')
  })

  it('runs while and until loops with a counter', () => {
    expect(out('i=0; while [ $i -lt 3 ]; do echo $i; i=$((i+1)); done')).toBe('0\n1\n2')
    expect(out('n=3; until [ $n -eq 1 ]; do n=$((n-1)); echo $n; done')).toBe('2\n1')
    expect(out('for a in 1 2; do for b in x y; do echo $a$b; done; done')).toBe('1x\n1y\n2x\n2y')
  })

  it('stops a loop that never ends and can run another one afterwards', () => {
    expect(out('while true; do true; done')).toContain('loop stopped after 200 iterations')
    expect(out('for x in ok; do echo $x; done')).toBe('ok')
  })

  it('tests files and strings', () => {
    expect(out('test -f /etc/hostname && echo file')).toBe('file')
    expect(out('[ -d /nope ] || echo missing')).toBe('missing')
    expect(out('[ abc = abc')).toContain("missing `]'")
  })

  it('reports syntax it cannot run', () => {
    const res = shell.run('case x in y) ;; esac')
    expect(res.exitCode).toBe(2)
    expect(res.lines[0]).toContain('not available')
  })
})
