import { describe, it, expect } from 'vitest'
import { createLinuxShell, purgeGuestStateForLab } from './linuxShell.js'

let seq = 0

function mkShell() {
  const labSessionId = `test-editor-${++seq}`
  purgeGuestStateForLab(labSessionId)
  return createLinuxShell({ name: 'rhel-server-01', guest_os: 'rhel9', ip: '10.20.30.41' }, { labSessionId })
}

describe('what the guest shell hands the editor', () => {
  it('opens a new file for vim and a system file read-only for another account', () => {
    const sh = mkShell()
    expect(sh.run('vi /tmp/a.txt').editor).toMatchObject({ tool: 'vim', new: true, readonly: false, writable: true })
    sh.switchUser('labuser')
    expect(sh.run('vi /etc/hosts').editor).toMatchObject({ readonly: true, writable: false })
    expect(sh.run('sudo vi /etc/hosts').editor).toMatchObject({ readonly: false, writable: true })
    expect(sh.run('view /etc/hosts').editor).toMatchObject({ tool: 'view', readonly: true })
  })

  it('opens the crontab spool and sudoers for root', () => {
    const sh = mkShell()
    expect(sh.run('crontab -e').editor.path).toBe('/var/spool/cron/root')
    expect(sh.run('visudo').editor.path).toBe('/etc/sudoers')
  })
})
