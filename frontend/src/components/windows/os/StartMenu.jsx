import { useMemo, useState } from 'react'
import { Power, Settings, FileText, User, Search, Lock, LogOut } from 'lucide-react'
import { useOS } from './store'
import { APPS, AppIcon } from './apps/registry'
import { pressable } from '../../../utils/a11y'

const PINNED = [
  { app: 'ServerManager', label: 'Server Manager', large: true },
  { app: 'Terminal', label: 'Windows PowerShell', props: { shell: 'ps' } },
  { app: 'Edge', label: 'Microsoft Edge' },
  { app: 'TaskManager', label: 'Task Manager' },
  { app: 'EventViewer', label: 'Event Viewer' },
  { app: 'ComputerManagement', label: 'Computer Management' },
  { app: 'Services', label: 'Services' },
  { app: 'RegistryEditor', label: 'Registry Editor' },
  { app: 'ADUC', label: 'AD Users & Computers' },
  { app: 'GPMC', label: 'Group Policy' },
  { app: 'IISManager', label: 'IIS Manager' },
  { app: 'Notepad', label: 'Notepad' },
]

// Full A–Z app catalog
const CATALOG = [
  ['Active Directory Users and Computers', 'ADUC'],
  ['Command Prompt', 'Terminal', { shell: 'cmd' }],
  ['Computer Management', 'ComputerManagement'],
  ['Control Panel', 'ControlPanel'],
  ['Calculator', 'Calculator'],
  ['DHCP Manager', 'DHCPManager'],
  ['Device Manager', 'DeviceManager'],
  ['Disk Management', 'DiskManagement'],
  ['DNS Manager', 'DNSManager'],
  ['Event Viewer', 'EventViewer'],
  ['File Explorer', 'FileExplorer', { path: 'This PC' }],
  ['Group Policy Management', 'GPMC'],
  ['Hyper-V Manager', 'HyperV'],
  ['Internet Information Services (IIS) Manager', 'IISManager'],
  ['Microsoft Edge', 'Edge'],
  ['Network Connections', 'NetworkConnections'],
  ['Notepad', 'Notepad'],
  ['Paint', 'Paint'],
  ['Print Management', 'PrintManagement'],
  ['Performance Monitor', 'PerformanceMonitor'],
  ['Registry Editor', 'RegistryEditor'],
  ['Certificates (Local Computer)', 'Certificates'],
  ['Server Manager', 'ServerManager'],
  ['Services', 'Services'],
  ['Settings', 'Settings'],
  ['System Information', 'SystemInformation'],
  ['Task Manager', 'TaskManager'],
  ['Task Scheduler', 'TaskScheduler'],
  ['Windows Defender Firewall with Advanced Security', 'FirewallAdvanced'],
  ['Windows PowerShell', 'Terminal', { shell: 'ps' }],
  ['Windows Security', 'WindowsSecurity'],
  ['WordPad', 'WordPad'],
]

export default function StartMenu() {
  const os = useOS()
  const [allApps, setAllApps] = useState(false)
  const [q, setQ] = useState('')

  const launch = (app, props, title) => { os.openApp(app, props || {}, { title: title || APPS[app]?.title }); os.setStartOpen(false) }

  const grouped = useMemo(() => {
    const filtered = CATALOG.filter(([label]) => label.toLowerCase().includes(q.toLowerCase()))
    const g = {}
    filtered.forEach((item) => { const L = item[0][0].toUpperCase(); (g[L] = g[L] || []).push(item) })
    return Object.entries(g).sort()
  }, [q])

  return (
    <div className="winos-startmenu" onMouseDown={(e) => e.stopPropagation()}>
      <div className="winos-sm-left">
        <UserMenu launch={launch} />
        <div className="sp" />
        <div className="winos-sm-btn" {...pressable(() => launch('FileExplorer', { path: 'This PC' }, 'This PC'))} title="File Explorer"><FileText size={20} /></div>
        <div className="winos-sm-btn" {...pressable(() => launch('Settings'))} title="Settings"><Settings size={20} /></div>
        <PowerBtn />
      </div>
      <div className="winos-sm-main">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Search size={15} color="#9a9a9a" />
          <input aria-label="Type here to search" className="winos-sm-search" style={{ flex: 1 }} placeholder="Type here to search" value={q} onChange={(e) => { setQ(e.target.value); setAllApps(true) }} autoFocus />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', margin: '4px 0' }}>
          <div className="winos-sm-section" style={{ margin: 0 }}>{allApps ? 'All apps' : 'Pinned'}</div>
          <span style={{ fontSize: '0.75rem', color: '#9ad1ff', cursor: 'default' }} {...pressable(() => { setAllApps(!allApps); setQ('') })}>{allApps ? 'Pinned ›' : 'All apps ›'}</span>
        </div>
        <div className="winos-sm-scroll">
          {!allApps ? (
            <div className="winos-tiles">
              {PINNED.map((p) => (
                <div key={p.label + p.app} className={`winos-tile ${p.large ? '' : 'sm'}`} {...pressable(() => launch(p.app, p.props, p.label))} style={p.large ? { gridColumn: 'span 2', height: 84 } : undefined}>
                  <AppIcon app={p.app} size={22} />
                  <div className="tt">{p.label}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="winos-applist">
              {grouped.map(([letter, items]) => (
                <div key={letter}>
                  <div className="ltr">{letter}</div>
                  {items.map((it) => (
                    <div key={it[0]} className="ai" {...pressable(() => launch(it[1], it[2], it[0]))}><AppIcon app={it[1]} size={18} />{it[0]}</div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function UserMenu({ launch }) {
  const os = useOS()
  const [open, setOpen] = useState(false)
  const user = os.currentUser || 'Administrator'

  return (
    <div style={{ position: 'relative' }}>
      <div className="winos-sm-btn" title={user} {...pressable(() => setOpen((o) => !o))}><User size={20} /></div>
      {open && (
        <div className="winos-ctx" style={{ position: 'absolute', bottom: 0, left: 48, width: 180 }} onMouseLeave={() => setOpen(false)}>
          <div className="winos-ctx-item" style={{ fontWeight: 600, cursor: 'default' }}>{user}</div>
          <div className="winos-ctx-item" style={{ fontSize: '0.75rem', color: '#888', cursor: 'default' }}>{os.computer || 'WIN-SERVER'}</div>
          <div className="winos-ctx-sep" />
          <div className="winos-ctx-item" {...pressable(() => { launch('FileExplorer', { path: 'C:\\Users\\Administrator' }, 'Administrator'); setOpen(false) })}>
            <User size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Change account settings
          </div>
          <div className="winos-ctx-item" {...pressable(() => { os.windows.forEach((w) => os.minimizeWindow(w.id)); os.setStartOpen(false); setOpen(false) })}>
            <Lock size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Lock
          </div>
          <div className="winos-ctx-item" {...pressable(() => { os.signOut(); setOpen(false); os.setStartOpen(false) })}>
            <LogOut size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Sign out
          </div>
        </div>
      )}
    </div>
  )
}

function PowerBtn() {
  const os = useOS()
  const [open, setOpen] = useState(false)

  const act = (state) => {
    if (state === 'sleep') os.setPowerState(state)
    else os.requestPower(state)
    setOpen(false)
  }

  return (
    <div style={{ position: 'relative' }}>
      <div className="winos-sm-btn" title="Power" {...pressable(() => setOpen((o) => !o))}><Power size={20} /></div>
      {open && (
        <div className="winos-ctx" style={{ position: 'absolute', bottom: 0, left: 48, width: 140 }} onMouseLeave={() => setOpen(false)}>
          <div className="winos-ctx-item" {...pressable(() => act('sleep'))}>Sleep</div>
          <div className="winos-ctx-item" {...pressable(() => act('shutdown'))}>Shut down</div>
          <div className="winos-ctx-item" {...pressable(() => act('restart'))}>Restart</div>
        </div>
      )}
    </div>
  )
}
