// The Terraform lab terminal: a real shell over a copy of the IDE's files, with aws and terraform added.
import { describe, it, expect, vi } from 'vitest'

vi.mock('../../utils/terraformAwsBridge', () => ({
  runAwsCommand: (args) => [`aws:${args.join(',')}`, 'i-0abc running'],
  runTerraformCommand: (args, files) => [`terraform:${args.join(',')}:${Object.keys(files).join(',')}`],
}))
vi.mock('@xterm/xterm/css/xterm.css', () => ({}))

import { createTerraformShell } from './TerraformAwsTerminal'

const make = () => {
  const filesRef = { current: { 'main.tf': 'resource "x" "y" {}' } }
  const shell = createTerraformShell(filesRef)
  return { filesRef, shell, out: (line) => shell.run(line).lines.join('\n') }
}

describe('Terraform lab shell', () => {
  it('has cd, cat and vi beside aws and terraform, with pipes and substitution', () => {
    const { shell, out } = make()
    expect(out('ls')).toContain('main.tf')
    expect(out('cat main.tf')).toContain('resource')
    expect(out('aws ec2 describe-instances | grep running')).toBe('i-0abc running')
    expect(out('terraform plan')).toBe('terraform:plan:main.tf')
    expect(out('echo "$(terraform version)"')).toBe('terraform:version:main.tf')
    out('mkdir /tmp/w && cd /tmp/w')
    expect(shell.prompt()).toContain(' w]$')
    expect(shell.run('vi notes').editor.writable).toBe(true)
    shell.dispose()
  })

  it('follows the editor and keeps the terminal from changing its files', () => {
    const { filesRef, shell, out } = make()
    filesRef.current = { 'vars.tf': 'variable "a" {}' }
    expect(out('ls')).toContain('vars.tf')
    expect(out('ls')).not.toContain('main.tf')
    expect(out('echo broken > vars.tf')).toContain('Not changed: vars.tf')
    expect(out('cat vars.tf')).toBe('variable "a" {}')
    expect(shell.run('vi vars.tf').editor.readonly).toBe(true)
    shell.dispose()
  })
})
