import { useCallback, useEffect, useState } from 'react'
import { ArrowUp, Folder, FileText } from 'lucide-react'
import { useOS } from '../../store'
import MMC, { q } from './MMC'
import { pressable } from '../../../../../utils/a11y'

/**
 * Graded-lab versions of the Windows management consoles. Each one is a thin spec over MMC: lists are the output of real
 * cmdlets on the lab's server model and every action runs a real command (shown in the status bar), so fixing something in
 * a console changes the same state the PowerShell console and the grader read.
 */

const gb = (v) => {
  const n = Number(String(v ?? '').replace(/[^\d.]/g, ''))
  return Number.isFinite(n) && n > 0 ? n : null
}

const needsText = (txt) => ({ needsRow: false, ...txt })

// ── Task Scheduler ───────────────────────────────────────────────────────────
export function GTaskScheduler() {
  const t = (r) => q(r.TaskName)
  const nodes = [{
    id: 'lib', label: 'Task Scheduler Library',
    view: {
      query: 'Get-ScheduledTask',
      columns: [
        { key: 'TaskName', label: 'Name' }, { key: 'State', label: 'Status' },
        { key: 'Triggers', label: 'Triggers', render: (r) => (r.Triggers || []).map((x) => `${x.Type}${x.At ? ` at ${x.At}` : ''}${x.Enabled === false ? ' (disabled)' : ''}`).join('; ') || '-' },
        { key: 'Actions', label: 'Action', render: (r) => (r.Actions || []).map((a) => `${a.Execute} ${a.Arguments || ''}`.trim()).join('; ') || '-' },
        { key: 'Principal', label: 'Run as', render: (r) => r.Principal?.UserId || '' },
      ],
      detail: (r) => `Get-ScheduledTaskInfo -TaskName ${t(r)}`,
      actions: [
        { label: 'Run', run: (r) => `Start-ScheduledTask -TaskName ${t(r)}` },
        { label: 'Enable', when: (r) => r.State === 'Disabled', run: (r) => `Enable-ScheduledTask -TaskName ${t(r)}` },
        { label: 'Disable', when: (r) => r.State !== 'Disabled', run: (r) => `Disable-ScheduledTask -TaskName ${t(r)}` },
        {
          label: 'Properties: Actions…',
          prompt: (r) => ({ title: `${r.TaskName} - Edit Action`, fields: [
            { name: 'program', label: 'Program/script', default: () => r.Actions?.[0]?.Execute || '' },
            { name: 'args', label: 'Add arguments', default: () => r.Actions?.[0]?.Arguments || '' }] }),
          build: (v, r) => `Set-ScheduledTask -TaskName ${t(r)} -Action (New-ScheduledTaskAction -Execute ${q(v.program)} -Argument ${q(v.args)})`,
        },
        {
          label: 'Properties: Triggers…',
          prompt: (r) => ({ title: `${r.TaskName} - New Trigger`, fields: [{ name: 'at', label: 'Daily at', default: () => r.Triggers?.[0]?.At || '2am' }] }),
          build: (v, r) => `Set-ScheduledTask -TaskName ${t(r)} -Trigger (New-ScheduledTaskTrigger -Daily -At ${q(v.at)})`,
        },
        { label: 'Delete', danger: true, confirm: (r) => `Delete the task ${r.TaskName}?`, run: (r) => `Unregister-ScheduledTask -TaskName ${t(r)} -Confirm:$false` },
      ],
    },
  }]
  return <MMC title="Task Scheduler" nodes={nodes} />
}

// ── Computer Management (Local Users and Groups, plus links to the other tools) ──────────
export function GComputerManagement() {
  const os = useOS()
  const open = (app) => os.openApp(app, {}, { title: app })
  const tool = (id, label, app, body) => ({ id, label, body: <div>{body}<div style={{ marginTop: 10 }}><button type="button" className="winos-btn primary" onClick={() => open(app)}>Open {label}</button></div></div> })
  const nodes = [
    tool('et', 'Event Viewer', 'EventViewer', 'System Tools > Event Viewer opens the full console with every log of this server.'),
    tool('ts', 'Task Scheduler', 'TaskScheduler', 'System Tools > Task Scheduler.'),
    {
      id: 'lug', label: 'Local Users and Groups', children: [
        {
          id: 'users', label: 'Users',
          view: {
            query: 'Get-LocalUser', columns: [{ key: 'Name', label: 'Name' }, { key: 'FullName', label: 'Full Name' }, { key: 'Description', label: 'Description' }, { key: 'Enabled', label: 'Enabled' }],
            actions: [
              { label: 'Disable account', when: (r) => r.Enabled, run: (r) => `Disable-LocalUser -Name ${q(r.Name)}` },
              { label: 'Enable account', when: (r) => !r.Enabled, run: (r) => `Enable-LocalUser -Name ${q(r.Name)}` },
            ],
          },
        },
        {
          id: 'groups', label: 'Groups',
          view: {
            query: 'Get-LocalGroup', columns: [{ key: 'Name', label: 'Name' }, { key: 'Description', label: 'Description' }],
            detail: (r) => `Get-LocalGroupMember -Group ${q(r.Name)}`,
            actions: [
              { label: 'Add to group…', prompt: (r) => ({ title: `Add Member to ${r.Name}`, text: 'Enter the account as DOMAIN\\name (for example CORP\\jsmith or CORP\\Contractors).', fields: [{ name: 'member', label: 'Member', default: '' }] }),
                build: (v, r) => `Add-LocalGroupMember -Group ${q(r.Name)} -Member ${q(v.member)}` },
              { label: 'Remove member…', prompt: (r) => ({ title: `Remove Member from ${r.Name}`, fields: [{ name: 'member', label: 'Member', default: '' }] }),
                build: (v, r) => `Remove-LocalGroupMember -Group ${q(r.Name)} -Member ${q(v.member)}` },
            ],
          },
        },
      ],
    },
    tool('perf', 'Performance Monitor', 'PerformanceMonitor', 'Monitoring Tools > Performance Monitor.'),
    tool('dm', 'Device Manager', 'DeviceManager', 'System Tools > Device Manager.'),
    tool('svc', 'Services', 'Services', 'Services and Applications > Services.'),
    tool('disk', 'Disk Management', 'DiskManagement', 'Storage > Disk Management.'),
  ]
  return <MMC title="Computer Management" nodes={nodes} initial="users" />
}

// ── Disk Management ──────────────────────────────────────────────────────────
export function GDiskManagement() {
  const nodes = [
    { id: 'vols', label: 'Volumes', view: {
      query: 'Get-Volume', columns: [{ key: 'DriveLetter', label: 'Volume' }, { key: 'FriendlyName', label: 'Layout / Label' }, { key: 'FileSystemType', label: 'File System' }, { key: 'HealthStatus', label: 'Status' }, { key: 'Size', label: 'Capacity' }, { key: 'SizeRemaining', label: 'Free Space' }],
    } },
    { id: 'disks', label: 'Disks and partitions', view: {
      query: 'Get-Disk | ForEach-Object { Get-Partition -DiskNumber $_.Number }',
      columns: [{ key: 'DiskNumber', label: 'Disk' }, { key: 'PartitionNumber', label: 'Partition' }, { key: 'DriveLetter', label: 'Volume' }, { key: 'Size', label: 'Size' }, { key: 'Type', label: 'Type' }],
      actions: [
        { label: 'Extend Volume…', when: (r) => !!r.DriveLetter,
          prompt: (r) => ({ title: `Extend Volume Wizard - ${r.DriveLetter}:`, text: 'Leave the size empty to use all the available space on the disk.', fields: [{ name: 'gb', label: 'New size (GB)', default: '' }] }),
          build: (v, r) => (gb(v.gb) ? `Resize-Partition -DriveLetter ${r.DriveLetter} -Size ${gb(v.gb)}GB` : `Resize-Partition -DriveLetter ${r.DriveLetter} -Size (Get-PartitionSupportedSize -DriveLetter ${r.DriveLetter}).SizeMax`) },
        { label: 'Format…', danger: true, when: (r) => !!r.DriveLetter && r.DriveLetter !== 'C', confirm: (r) => `Formatting volume ${r.DriveLetter}: erases all data on it. Continue?`, run: (r) => `Format-Volume -DriveLetter ${r.DriveLetter} -Confirm:$false` },
      ],
      detail: (r) => (r.DriveLetter ? `Get-PartitionSupportedSize -DriveLetter ${r.DriveLetter}` : 'Get-Disk'),
    } },
  ]
  return <MMC title="Disk Management" nodes={nodes} initial="disks" />
}

// ── Hyper-V Manager ─────────────────────────────────────────────────────────
export function GHyperV() {
  const nodes = [
    { id: 'vms', label: 'Virtual Machines', view: {
      query: 'Get-VM', columns: [{ key: 'Name', label: 'Name' }, { key: 'State', label: 'State' }, { key: 'CPUUsage', label: 'CPU Usage' }, { key: 'MemoryAssigned', label: 'Assigned Memory' }, { key: 'Uptime', label: 'Uptime' }, { key: 'Status', label: 'Status' }],
      detail: (r) => `Get-VMHardDiskDrive -VMName ${q(r.Name)}; Get-VMNetworkAdapter -VMName ${q(r.Name)}; Get-VMMemory -VMName ${q(r.Name)}`,
      actions: [
        { label: 'Start', when: (r) => r.State !== 'Running', run: (r) => `Start-VM -Name ${q(r.Name)}` },
        { label: 'Turn Off…', danger: true, when: (r) => r.State === 'Running', confirm: (r) => `Turn off ${r.Name}? This is like pulling the power cable.`, run: (r) => `Stop-VM -Name ${q(r.Name)}` },
        { label: 'Settings…', when: (r) => r.State !== 'Running',
          prompt: (r) => ({ title: `Settings for ${r.Name}`, text: 'Leave a field empty to keep it unchanged. The VM must be off to change these.', fields: [
            { name: 'disk', label: 'Hard drive (VHDX path)', default: '' },
            { name: 'switch', label: 'Network adapter: virtual switch', default: '' },
            { name: 'mem', label: 'Startup memory (GB)', default: '' }] }),
          build: (v, r) => [
            v.disk ? `Set-VMHardDiskDrive -VMName ${q(r.Name)} -ControllerType SCSI -ControllerNumber 0 -ControllerLocation 0 -Path ${q(v.disk)}` : '',
            v.switch ? `Connect-VMNetworkAdapter -VMName ${q(r.Name)} -SwitchName ${q(v.switch)}` : '',
            gb(v.mem) ? `Set-VMMemory -VMName ${q(r.Name)} -StartupBytes ${gb(v.mem)}GB` : ''].filter(Boolean).join('; ') || 'Get-VM' },
      ],
    } },
    { id: 'sw', label: 'Virtual Switch Manager', view: { query: 'Get-VMSwitch', columns: [{ key: 'Name', label: 'Name' }, { key: 'SwitchType', label: 'Type' }, { key: 'NetAdapterInterfaceDescription', label: 'External network' }] } },
  ]
  return <MMC title="Hyper-V Manager" nodes={nodes} />
}

// ── DNS Manager ──────────────────────────────────────────────────────────────
export function GDNSManager() {
  const zoneNode = (z) => ({
    id: `zone:${z.ZoneName}`, label: z.ZoneName,
    view: {
      query: `Get-DnsServerResourceRecord -ZoneName ${q(z.ZoneName)}`,
      columns: [{ key: 'HostName', label: 'Name' }, { key: 'RecordType', label: 'Type' }, { key: 'RecordData', label: 'Data' }, { key: 'Timestamp', label: 'Timestamp' }, { key: 'TimeToLive', label: 'TTL' }],
      actions: [
        needsText({ label: 'New Host (A)…', prompt: { title: 'New Host', fields: [{ name: 'name', label: 'Name', default: '' }, { name: 'ip', label: 'IP address', default: '' }] },
          build: (v) => `Add-DnsServerResourceRecordA -ZoneName ${q(z.ZoneName)} -Name ${q(v.name)} -IPv4Address ${q(v.ip)}` }),
        needsText({ label: 'New Alias (CNAME)…', prompt: { title: 'New Alias', fields: [{ name: 'name', label: 'Alias name', default: '' }, { name: 'target', label: 'Fully qualified name for target host', default: '' }] },
          build: (v) => `Add-DnsServerResourceRecordCName -ZoneName ${q(z.ZoneName)} -Name ${q(v.name)} -HostNameAlias ${q(v.target)}` }),
        { label: 'Delete record', danger: true, when: (r) => ['A', 'CNAME'].includes(r.RecordType), confirm: (r) => `Delete the ${r.RecordType} record ${r.HostName} (${r.RecordData})?`,
          run: (r) => `Remove-DnsServerResourceRecord -ZoneName ${q(z.ZoneName)} -Name ${q(r.HostName)} -RRType ${r.RecordType} -RecordData ${q(r.RecordData)} -Force` },
        needsText({ label: 'Zone aging…', prompt: { title: `${z.ZoneName} - Aging`, text: 'Enable aging and set the refresh and no-refresh intervals (d.hh:mm:ss).', fields: [{ name: 'ref', label: 'Refresh interval', default: '7.00:00:00' }, { name: 'norf', label: 'No-refresh interval', default: '7.00:00:00' }] },
          build: (v) => `Set-DnsServerZoneAging -Name ${q(z.ZoneName)} -Aging $true -RefreshInterval ${v.ref} -NoRefreshInterval ${v.norf}` }),
      ],
    },
  })
  const nodes = [
    { id: 'zones', label: 'Forward Lookup Zones', preload: true, childrenQuery: { command: 'Get-DnsServerZone', child: (o) => zoneNode(o) },
      view: { query: 'Get-DnsServerZone', columns: [{ key: 'ZoneName', label: 'Zone' }, { key: 'ZoneType', label: 'Type' }, { key: 'DynamicUpdate', label: 'Dynamic updates' }, { key: 'IsDsIntegrated', label: 'AD-integrated' }, { key: 'SecureSecondaries', label: 'Zone transfers' }],
        actions: [{ label: 'Allow transfer to…', prompt: (r) => ({ title: `${r.ZoneName} - Zone Transfers`, fields: [{ name: 'srv', label: 'Secondary server IP', default: '' }] }),
          build: (v, r) => `Set-DnsServerPrimaryZone -Name ${q(r.ZoneName)} -SecureSecondaries TransferToSecureServers -SecondaryServers ${v.srv} -Notify Notify` }] } },
    { id: 'fwd', label: 'Forwarders', intro: 'Server properties > Forwarders. Names that no zone answers are sent to these servers.',
      view: { query: 'Get-DnsServerForwarder', columns: [{ key: 'IPAddress', label: 'Forwarder IP addresses' }, { key: 'UseRootHint', label: 'Use root hints' }, { key: 'Timeout', label: 'Timeout (s)' }],
        actions: [needsText({ label: 'Edit forwarders…', prompt: { title: 'Edit Forwarders', text: 'Comma-separated IP addresses.', fields: [{ name: 'ips', label: 'IP addresses', default: '' }] }, build: (v) => `Set-DnsServerForwarder -IPAddress ${v.ips.replace(/\s+/g, '')}` })] } },
    { id: 'rec', label: 'Recursion', intro: 'Server properties > Advanced > Disable recursion.',
      view: { query: 'Get-DnsServerRecursion', columns: [{ key: 'Enable', label: 'Recursion enabled' }, { key: 'Timeout', label: 'Timeout (s)' }],
        actions: [needsText({ label: 'Enable recursion', run: () => 'Set-DnsServerRecursion -Enable $true' }), needsText({ label: 'Disable recursion', danger: true, run: () => 'Set-DnsServerRecursion -Enable $false' })] } },
    { id: 'scav', label: 'Scavenging', view: { query: 'Get-DnsServerScavenging', columns: [{ key: 'ScavengingState', label: 'Scavenging' }, { key: 'ScavengingInterval', label: 'Interval' }, { key: 'RefreshInterval', label: 'Refresh' }, { key: 'NoRefreshInterval', label: 'No-refresh' }, { key: 'LastScavengeTime', label: 'Last scavenge' }],
      actions: [needsText({ label: 'Set aging/scavenging…', prompt: { title: 'Server Aging/Scavenging Properties', fields: [{ name: 'iv', label: 'Scavenging period (d.hh:mm:ss)', default: '7.00:00:00' }] }, build: (v) => `Set-DnsServerScavenging -ScavengingState $true -ScavengingInterval ${v.iv}` }),
        needsText({ label: 'Scavenge now', run: () => 'Start-DnsServerScavenging -Force' })] } },
  ]
  return <MMC title="DNS Manager" nodes={nodes} initial="zones" />
}

// ── DHCP ─────────────────────────────────────────────────────────────────────
export function GDHCPManager() {
  const sid = (r) => q(r.ScopeId)
  const nodes = [
    { id: 'scopes', label: 'IPv4 Scopes', view: {
      query: 'Get-DhcpServerv4Scope', columns: [{ key: 'ScopeId', label: 'Scope address' }, { key: 'Name', label: 'Scope name' }, { key: 'State', label: 'Status' }, { key: 'StartRange', label: 'Start' }, { key: 'EndRange', label: 'End' }, { key: 'LeaseDuration', label: 'Lease' }],
      detail: (r) => `Get-DhcpServerv4ScopeStatistics -ScopeId ${sid(r)}`,
      actions: [
        { label: 'Activate', when: (r) => r.State !== 'Active', run: (r) => `Set-DhcpServerv4Scope -ScopeId ${sid(r)} -State Active` },
        { label: 'Deactivate', when: (r) => r.State === 'Active', run: (r) => `Set-DhcpServerv4Scope -ScopeId ${sid(r)} -State InActive` },
        { label: 'Properties…', prompt: (r) => ({ title: `Scope ${r.ScopeId} Properties`, fields: [{ name: 'start', label: 'Start IP address', default: () => r.StartRange }, { name: 'end', label: 'End IP address', default: () => r.EndRange }, { name: 'lease', label: 'Lease duration (hh:mm:ss)', default: '08:00:00' }] }),
          build: (v, r) => `Set-DhcpServerv4Scope -ScopeId ${sid(r)} -StartRange ${v.start} -EndRange ${v.end} -LeaseDuration ${v.lease}` },
        { label: 'Configure Options…', prompt: (r) => ({ title: `Scope Options (${r.ScopeId})`, text: 'Leave a field empty to keep it unchanged.', fields: [{ name: 'router', label: '003 Router', default: '' }, { name: 'dns', label: '006 DNS Servers (comma-separated)', default: '' }, { name: 'domain', label: '015 DNS Domain Name', default: '' }] }),
          build: (v, r) => `Set-DhcpServerv4OptionValue -ScopeId ${sid(r)}${v.router ? ` -Router ${v.router}` : ''}${v.dns ? ` -DnsServer ${v.dns.replace(/\s+/g, '')}` : ''}${v.domain ? ` -DnsDomain ${v.domain}` : ''}` },
      ],
    } },
    { id: 'opts', label: 'Scope Options (all scopes)', view: { query: 'Get-DhcpServerv4Scope | ForEach-Object { Get-DhcpServerv4OptionValue -ScopeId $_.ScopeId }', columns: [{ key: 'OptionId', label: 'Option' }, { key: 'Name', label: 'Name' }, { key: 'Value', label: 'Value' }] } },
    { id: 'leases', label: 'Address Leases', view: { query: 'Get-DhcpServerv4Scope | ForEach-Object { Get-DhcpServerv4Lease -ScopeId $_.ScopeId }', columns: [{ key: 'IPAddress', label: 'Client IP' }, { key: 'HostName', label: 'Name' }, { key: 'ClientId', label: 'Unique ID' }, { key: 'AddressState', label: 'State' }, { key: 'LeaseExpiryTime', label: 'Lease expiration' }] } },
    { id: 'auth', label: 'Authorized servers', view: { query: 'Get-DhcpServerInDC', columns: [{ key: 'IPAddress', label: 'IP' }, { key: 'DnsName', label: 'Name' }],
      actions: [needsText({ label: 'Authorize this server…', prompt: { title: 'Authorize DHCP Server', fields: [{ name: 'name', label: 'DNS name', default: '' }, { name: 'ip', label: 'IP address', default: '' }] }, build: (v) => `Add-DhcpServerInDC -DnsName ${q(v.name)} -IPAddress ${v.ip}` })] } },
  ]
  return <MMC title="DHCP" nodes={nodes} />
}

// ── Group Policy Management ──────────────────────────────────────────────────
export function GGPMC() {
  const nodes = [{
    id: 'gpos', label: 'Group Policy Objects', view: {
      query: 'Get-GPO -All', columns: [{ key: 'DisplayName', label: 'Name' }, { key: 'GpoStatus', label: 'GPO Status' }, { key: 'ModificationTime', label: 'Modified' }],
      detail: (r) => `Get-GPPermission -Name ${q(r.DisplayName)} -All`,
      actions: [
        { label: 'Set registry policy…', prompt: (r) => ({ title: `Edit ${r.DisplayName}`, text: 'Administrative Templates > registry-based policy.', fields: [{ name: 'key', label: 'Key (HKLM\\...)', default: '' }, { name: 'name', label: 'Value name', default: '' }, { name: 'type', label: 'Type', default: 'String', options: ['String', 'DWord'] }, { name: 'value', label: 'Value', default: '' }] }),
          build: (v, r) => `Set-GPRegistryValue -Name ${q(r.DisplayName)} -Key ${q(v.key)} -ValueName ${q(v.name)} -Type ${v.type} -Value ${v.type === 'DWord' ? v.value : q(v.value)}` },
        needsText({ label: 'Group Policy Update…', prompt: { title: 'Force Group Policy Update', fields: [{ name: 'pc', label: 'Computer', default: '' }] }, build: (v) => `Invoke-GPUpdate -Computer ${q(v.pc)} -Force` }),
      ],
    },
  }]
  return <MMC title="Group Policy Management" nodes={nodes} />
}

// ── IIS Manager ──────────────────────────────────────────────────────────────
export function GIISManager() {
  const nodes = [
    { id: 'sites', label: 'Sites', view: {
      query: 'Get-Website', columns: [{ key: 'Name', label: 'Name' }, { key: 'ID', label: 'ID' }, { key: 'State', label: 'Status' }, { key: 'Bindings', label: 'Binding' }, { key: 'PhysicalPath', label: 'Path' }],
      detail: (r) => `Get-WebBinding -Name ${q(r.Name)}`,
      actions: [
        { label: 'Start', when: (r) => r.State !== 'Started', run: (r) => `Start-Website -Name ${q(r.Name)}` },
        { label: 'Stop', when: (r) => r.State === 'Started', run: (r) => `Stop-Website -Name ${q(r.Name)}` },
        { label: 'Add binding…', prompt: (r) => ({ title: `Add Site Binding (${r.Name})`, fields: [{ name: 'proto', label: 'Type', default: 'http', options: ['http', 'https'] }, { name: 'port', label: 'Port', default: '80' }, { name: 'host', label: 'Host name', default: '' }] }),
          build: (v, r) => `New-WebBinding -Name ${q(r.Name)} -Protocol ${v.proto} -Port ${v.port}${v.host ? ` -HostHeader ${q(v.host)}` : ''}` },
        { label: 'Edit binding host name…', prompt: (r) => ({ title: `Edit Site Binding (${r.Name})`, fields: [{ name: 'info', label: 'Binding (IP:port:host)', default: '*:80:' }, { name: 'host', label: 'New host name', default: '' }] }),
          build: (v, r) => `Set-WebBinding -Name ${q(r.Name)} -BindingInformation ${q(v.info)} -PropertyName HostHeader -Value ${q(v.host)}` },
        { label: 'SSL certificate…', prompt: (r) => ({ title: `SSL Certificate (${r.Name})`, text: 'Pick the certificate by thumbprint (see Server Certificates).', fields: [{ name: 'thumb', label: 'Thumbprint', default: '' }] }),
          build: (v, r) => `$b = Get-WebBinding -Name ${q(r.Name)} -Protocol https; $b.AddSslCertificate(${q(v.thumb)}, 'my')` },
      ],
    } },
    { id: 'pools', label: 'Application Pools', view: {
      query: 'Get-IISAppPool', columns: [{ key: 'Name', label: 'Name' }, { key: 'Status', label: 'Status' }, { key: 'ManagedRuntimeVersion', label: '.NET CLR' }, { key: 'Identity', label: 'Identity' }],
      actions: [
        { label: 'Start', when: (r) => r.Status !== 'Started', run: (r) => `Start-WebAppPool -Name ${q(r.Name)}` },
        { label: 'Stop', when: (r) => r.Status === 'Started', run: (r) => `Stop-WebAppPool -Name ${q(r.Name)}` },
        { label: 'Advanced Settings: Identity…', prompt: (r) => ({ title: `Application Pool Identity (${r.Name})`, fields: [{ name: 'user', label: 'User name', default: () => r.Identity }, { name: 'pw', label: 'Password', default: '', type: 'password' }] }),
          build: (v, r) => `Set-ItemProperty IIS:\\AppPools\\${r.Name} -Name processModel -Value @{userName=${q(v.user)};password=${q(v.pw)};identityType=3}` },
      ],
    } },
    { id: 'certs', label: 'Server Certificates', view: { query: 'Get-ChildItem Cert:\\LocalMachine\\My', columns: [{ key: 'Subject', label: 'Name' }, { key: 'Issuer', label: 'Issued by' }, { key: 'NotAfter', label: 'Expiration date' }, { key: 'Thumbprint', label: 'Certificate hash' }, { key: 'HasPrivateKey', label: 'Private key' }] } },
  ]
  return <MMC title="Internet Information Services (IIS) Manager" nodes={nodes} />
}

// ── Windows Defender Firewall ───────────────────────────────────────────────
export function GFirewall() {
  const nodes = [
    { id: 'in', label: 'Inbound Rules', view: {
      query: 'Get-NetFirewallRule', filter: (r) => r.Direction === 'Inbound',
      columns: [{ key: 'DisplayName', label: 'Name' }, { key: 'DisplayGroup', label: 'Group' }, { key: 'Profile', label: 'Profile' }, { key: 'Enabled', label: 'Enabled' }, { key: 'Action', label: 'Action' }],
      actions: [
        { label: 'Enable Rule', when: (r) => !r.Enabled, run: (r) => `Enable-NetFirewallRule -DisplayName ${q(r.DisplayName)}` },
        { label: 'Disable Rule', when: (r) => r.Enabled, run: (r) => `Disable-NetFirewallRule -DisplayName ${q(r.DisplayName)}` },
        { label: 'Delete', danger: true, confirm: (r) => `Delete the rule ${r.DisplayName}?`, run: (r) => `Remove-NetFirewallRule -DisplayName ${q(r.DisplayName)}` },
        needsText({ label: 'New Rule…', prompt: { title: 'New Inbound Rule', fields: [{ name: 'name', label: 'Name', default: '' }, { name: 'port', label: 'Local port', default: '' }, { name: 'remote', label: 'Remote address', default: 'Any' }, { name: 'action', label: 'Action', default: 'Allow', options: ['Allow', 'Block'] }] },
          build: (v) => `New-NetFirewallRule -DisplayName ${q(v.name)} -Direction Inbound -Protocol TCP -LocalPort ${v.port} -RemoteAddress ${v.remote} -Action ${v.action}` }),
      ],
    } },
    { id: 'prof', label: 'Firewall profiles', view: { query: 'Get-NetFirewallProfile', columns: [{ key: 'Name', label: 'Profile' }, { key: 'Enabled', label: 'State' }],
      actions: [{ label: 'Turn on', when: (r) => !r.Enabled, run: (r) => `Set-NetFirewallProfile -Profile ${r.Name} -Enabled True` }, { label: 'Turn off', danger: true, when: (r) => r.Enabled, confirm: (r) => `Turn off the ${r.Name} firewall profile?`, run: (r) => `Set-NetFirewallProfile -Profile ${r.Name} -Enabled False` }] } },
  ]
  return <MMC title="Windows Defender Firewall with Advanced Security" nodes={nodes} />
}

// ── Task Manager ─────────────────────────────────────────────────────────────
export function GTaskManager() {
  const nodes = [
    { id: 'procs', label: 'Processes', view: {
      query: 'Get-Process | Sort-Object CPU -Descending',
      columns: [{ key: 'ProcessName', label: 'Name' }, { key: 'Id', label: 'PID' }, { key: 'CPU', label: 'CPU time (s)' }, { key: 'WS', label: 'Memory (MB)', render: (r) => (Number(r.WS) ? (Number(r.WS) / 1048576).toFixed(1) : String(r.WS || '')) }, { key: 'UserName', label: 'User name' }],
      actions: [{ label: 'End task', danger: true, confirm: (r) => `End ${r.ProcessName} (PID ${r.Id})? Unsaved data will be lost.`, run: (r) => `Stop-Process -Id ${r.Id} -Force` }],
    } },
    { id: 'perf', label: 'Performance', view: { query: 'Get-CimInstance Win32_Processor', columns: [{ key: 'Name', label: 'CPU' }, { key: 'LoadPercentage', label: 'Utilization %' }, { key: 'NumberOfCores', label: 'Cores' }],
      detail: () => 'Get-CimInstance Win32_OperatingSystem' } },
    { id: 'uptime', label: 'System / Uptime', view: { query: 'Get-CimInstance Win32_OperatingSystem', columns: [{ key: 'CSName', label: 'Computer' }, { key: 'LastBootUpTime', label: 'Last boot' }, { key: 'NumberOfProcesses', label: 'Processes' }, { key: 'FreePhysicalMemory', label: 'Free memory (KB)' }, { key: 'TotalVisibleMemorySize', label: 'Total (KB)' }] } },
  ]
  return <MMC title="Task Manager" nodes={nodes} />
}

// ── Print Management ─────────────────────────────────────────────────────────
export function GPrintManagement() {
  const nodes = [{
    id: 'prn', label: 'Printers', view: {
      query: 'Get-Printer', columns: [{ key: 'Name', label: 'Printer Name' }, { key: 'DriverName', label: 'Driver' }, { key: 'PortName', label: 'Port' }, { key: 'Shared', label: 'Shared' }],
      detail: (r) => `Get-PrintJob -PrinterName ${q(r.Name)}`,
      actions: [
        { label: 'Cancel job…', prompt: (r) => ({ title: `Cancel print job (${r.Name})`, fields: [{ name: 'id', label: 'Job ID', default: '' }] }), build: (v, r) => `Remove-PrintJob -PrinterName ${q(r.Name)} -ID ${v.id}` },
        { label: 'Print test page', run: (r) => `'Test page' | Out-Printer -Name ${q(r.Name)}` },
      ],
    },
  }]
  return <MMC title="Print Management" nodes={nodes} />
}

// ── Certificates (Local Computer) ───────────────────────────────────────────
export function GCertificates() {
  const store = (id, label, path) => ({
    id, label, view: {
      query: `Get-ChildItem ${path}`,
      columns: [{ key: 'Subject', label: 'Issued To' }, { key: 'Issuer', label: 'Issued By' }, { key: 'NotAfter', label: 'Expiration Date' }, { key: 'Thumbprint', label: 'Thumbprint' }, { key: 'HasPrivateKey', label: 'Private key' }],
      actions: [
        { label: 'Delete', danger: true, confirm: (r) => `Delete the certificate ${r.Subject}?`, run: (r) => `Remove-Item ${path}\\${r.Thumbprint}` },
        needsText({ label: 'Import PFX…', prompt: { title: 'Certificate Import Wizard', fields: [{ name: 'file', label: 'File', default: '' }, { name: 'pw', label: 'Password', default: '', type: 'password' }] },
          build: (v) => `Import-PfxCertificate -FilePath ${q(v.file)} -CertStoreLocation ${path} -Password (ConvertTo-SecureString ${q(v.pw)} -AsPlainText -Force)` }),
      ],
    },
  })
  return <MMC title="Certificates (Local Computer)" nodes={[store('my', 'Personal', 'Cert:\\LocalMachine\\My'), store('root', 'Trusted Root Certification Authorities', 'Cert:\\LocalMachine\\Root')]} />
}

// ── Windows Security ─────────────────────────────────────────────────────────
export function GWindowsSecurity() {
  const exe = '& "C:\\Program Files\\Windows Defender\\MpCmdRun.exe"'
  const nodes = [
    { id: 'hist', label: 'Protection history', view: {
      query: 'Get-MpThreat', columns: [{ key: 'ThreatName', label: 'Threat' }, { key: 'SeverityID', label: 'Severity' }, { key: 'IsActive', label: 'Active' }],
      detail: () => 'Get-MpThreatDetection',
      actions: [{ label: 'Restore from quarantine', run: (r) => `${exe} -Restore -Name ${q(r.ThreatName)} -All` }],
    } },
    { id: 'excl', label: 'Exclusions', view: {
      query: 'Get-MpPreference | ForEach-Object { $_.ExclusionPath }', columns: [{ key: 'Value', label: 'Excluded folder or file' }],
      actions: [needsText({ label: 'Add an exclusion…', prompt: { title: 'Add an exclusion', fields: [{ name: 'path', label: 'Folder or file path', default: '' }] }, build: (v) => `Add-MpPreference -ExclusionPath ${q(v.path)}` }),
        { label: 'Remove', danger: true, run: (r) => `Remove-MpPreference -ExclusionPath ${q(r.Value)}` }],
    } },
    { id: 'rtp', label: 'Virus & threat protection settings', view: {
      query: 'Get-MpComputerStatus', columns: [{ key: 'RealTimeProtectionEnabled', label: 'Real-time protection' }, { key: 'AntivirusEnabled', label: 'Antivirus' }, { key: 'AntivirusSignatureLastUpdated', label: 'Signatures updated' }],
      actions: [needsText({ label: 'Turn real-time protection on', run: () => 'Set-MpPreference -DisableRealtimeMonitoring $false' }), needsText({ label: 'Turn real-time protection off', danger: true, confirm: 'Real-time protection protects this server from threats. Turn it off?', run: () => 'Set-MpPreference -DisableRealtimeMonitoring $true' })],
    } },
  ]
  return <MMC title="Windows Security" nodes={nodes} />
}

// ── Registry Editor ──────────────────────────────────────────────────────────
function regNode(path, label) {
  return {
    id: `reg:${path}`, label: label || path.split('\\').pop(),
    childrenQuery: { command: `Get-ChildItem ${q(path)}`, child: (o) => regNode(`${path}\\${o.PSChildName}`, o.PSChildName) },
    view: {
      query: `Get-ItemProperty ${q(path)}`,
      transform: (objs) => (objs[0] ? Object.entries(objs[0]).filter(([k]) => !k.startsWith('PS') && !k.startsWith('_')).map(([k, v]) => ({ Name: k, Data: Array.isArray(v) ? v.join(' ') : v, Type: typeof v === 'number' ? 'REG_DWORD' : 'REG_SZ' })) : []),
      columns: [{ key: 'Name', label: 'Name' }, { key: 'Type', label: 'Type' }, { key: 'Data', label: 'Data' }],
      empty: '(value not set)',
      actions: [
        { label: 'Modify…', prompt: (r) => ({ title: 'Edit Value', fields: [{ name: 'name', label: 'Value name', default: () => r.Name }, { name: 'data', label: 'Value data', default: () => String(r.Data ?? '') }] }),
          build: (v) => `Set-ItemProperty ${q(path)} -Name ${q(v.name)} -Value ${/^\d+$/.test(v.data) ? v.data : q(v.data)}` },
        { label: 'Delete value', danger: true, confirm: (r) => `Delete the value ${r.Name}?`, run: (r) => `Remove-ItemProperty ${q(path)} -Name ${q(r.Name)}` },
        needsText({ label: 'New value…', prompt: { title: 'New Value', fields: [{ name: 'name', label: 'Name', default: '' }, { name: 'data', label: 'Value data', default: '' }] }, build: (v) => `New-ItemProperty ${q(path)} -Name ${q(v.name)} -Value ${/^\d+$/.test(v.data) ? v.data : q(v.data)} -PropertyType ${/^\d+$/.test(v.data) ? 'DWord' : 'String'}` }),
        needsText({ label: 'Delete key', danger: true, confirm: `Delete the key ${path} and everything below it?`, run: () => `Remove-Item ${q(path)} -Recurse` }),
        needsText({ label: 'Rename key…', prompt: { title: 'Rename Key', fields: [{ name: 'name', label: 'New name', default: '' }] }, build: (v) => `Rename-Item ${q(path)} -NewName ${q(v.name)}` }),
      ],
    },
  }
}
export function GRegistryEditor() {
  const nodes = [{ id: 'computer', label: 'Computer', children: [regNode('HKLM:\\SOFTWARE', 'HKEY_LOCAL_MACHINE\\SOFTWARE'), regNode('HKLM:\\SYSTEM', 'HKEY_LOCAL_MACHINE\\SYSTEM'), regNode('HKCU:\\SOFTWARE', 'HKEY_CURRENT_USER\\SOFTWARE')], body: 'Expand a key on the left to see its values.' }]
  return <MMC title="Registry Editor" nodes={nodes} initial="computer" />
}

// ── Network Connections ──────────────────────────────────────────────────────
export function GNetworkConnections() {
  const nodes = [
    { id: 'dns', label: 'Ethernet0: IPv4 DNS', view: { query: 'Get-DnsClientServerAddress', columns: [{ key: 'InterfaceAlias', label: 'Adapter' }, { key: 'AddressFamily', label: 'Family' }, { key: 'ServerAddresses', label: 'DNS servers' }],
      actions: [
        { label: 'Properties: DNS servers…', prompt: () => ({ title: 'Internet Protocol Version 4 (TCP/IPv4) Properties', text: 'Comma-separated DNS server addresses.', fields: [{ name: 'dns', label: 'DNS servers', default: '' }] }), build: (v, r) => `Set-DnsClientServerAddress -InterfaceAlias ${r.InterfaceAlias} -ServerAddresses ${v.dns.replace(/\s+/g, '')}` },
        { label: 'Disable then enable (restart adapter)', run: (r) => `Restart-NetAdapter -Name ${r.InterfaceAlias}` },
      ] } },
    { id: 'prof', label: 'Network profile', view: { query: 'Get-NetConnectionProfile', columns: [{ key: 'Name', label: 'Network' }, { key: 'InterfaceAlias', label: 'Adapter' }, { key: 'NetworkCategory', label: 'Category' }, { key: 'IPv4Connectivity', label: 'IPv4' }],
      actions: [{ label: 'Make network Private', run: (r) => `Set-NetConnectionProfile -InterfaceAlias ${r.InterfaceAlias} -NetworkCategory Private` }, { label: 'Make network Public', run: (r) => `Set-NetConnectionProfile -InterfaceAlias ${r.InterfaceAlias} -NetworkCategory Public` }] } },
  ]
  return <MMC title="Network Connections" nodes={nodes} />
}

// ── File Explorer ────────────────────────────────────────────────────────────
export function GFileExplorer({ win }) {
  const labQuery = useOS((s) => s.labQuery)
  const labCommand = useOS((s) => s.labCommand)
  const [path, setPath] = useState(win?.props?.path && win.props.path !== 'This PC' ? win.props.path : 'This PC')
  const [rows, setRows] = useState([])
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [sel, setSel] = useState(null)
  const load = useCallback(async () => {
    if (!labQuery) return
    const res = path === 'This PC' ? await labQuery('Get-Volume') : await labQuery(`Get-ChildItem -Force ${q(path)}`)
    if (res?.ok === false) { setErr(res.stderr || 'The path does not exist.'); setRows([]); return }
    setErr('')
    setRows((res?.objects || []).filter((o) => o && typeof o === 'object'))
    setSel(null)
  }, [labQuery, path])
  useEffect(() => { load() }, [load])
  const up = () => { if (path === 'This PC') return; const p = path.replace(/\\$/, ''); const i = p.lastIndexOf('\\'); setPath(i <= 2 ? (/^[A-Za-z]:$/.test(p.slice(0, i + 1).replace(/\\$/, '')) && i === 2 ? p.slice(0, 3) : 'This PC') : p.slice(0, i)) }
  const run = async (cmd) => { const r = await labCommand(cmd, 'ps'); setMsg(r?.stderr || r?.stdout || 'Done'); load() }
  const isDrive = path === 'This PC'
  const row = sel != null ? rows[sel] : null
  return (
    <div className="winos-app" data-testid="graded-explorer">
      <div className="winos-toolbar">
        <button type="button" className="winos-btn" onClick={up} aria-label="Up"><ArrowUp size={13} /></button>
        <input className="winos-input" style={{ flex: 1 }} value={path} onChange={(e) => setPath(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') load() }} aria-label="Address" />
        {!isDrive && <button type="button" className="winos-btn" onClick={() => { const n = window.prompt('Folder name'); if (n) run(`New-Item -ItemType Directory -Path ${q(`${path.replace(/\\$/, '')}\\${n}`)}`) }}>New folder</button>}
        <button type="button" className="winos-btn" disabled={!row || isDrive} onClick={() => { if (row && window.confirm(`Delete ${row.Name}?`)) run(`Remove-Item ${q(row.FullName)} -Recurse -Force`) }}>Delete</button>
        <button type="button" className="winos-btn" disabled={!row || isDrive} onClick={() => { const n = row && window.prompt('New name', row.Name); if (n) run(`Rename-Item ${q(row.FullName)} ${q(n)}`) }}>Rename</button>
      </div>
      {err && <div role="alert" style={{ padding: '6px 10px', background: '#fde7e9', color: '#c42b1c', fontSize: 12 }}>{err}</div>}
      <div className="winos-main" style={{ flex: 1 }}>
        <table className="winos-table">
          <thead><tr>{isDrive ? <><th>Name</th><th>File system</th><th>Free</th><th>Size</th></> : <><th>Name</th><th>Date modified</th><th>Type</th><th>Size</th></>}</tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className={sel === i ? 'sel' : ''} {...pressable(() => setSel(i), { onDoubleClick: () => { if (isDrive) setPath(`${r.DriveLetter}:\\`); else if (String(r.Mode || '').startsWith('d')) setPath(r.FullName) }, role: null })}>
                {isDrive ? <><td><Folder size={13} /> {r.FriendlyName || 'Local Disk'} ({r.DriveLetter}:)</td><td>{r.FileSystemType}</td><td>{String(r.SizeRemaining)}</td><td>{String(r.Size)}</td></>
                  : <><td>{String(r.Mode || '').startsWith('d') ? <Folder size={13} /> : <FileText size={13} />} {r.Name}</td><td>{String(r.LastWriteTime || '')}</td><td>{String(r.Mode || '').startsWith('d') ? 'File folder' : 'File'}</td><td>{String(r.Mode || '').startsWith('d') ? '' : String(r.Length ?? '')}</td></>}
              </tr>
            ))}
            {!rows.length && !err && <tr><td colSpan={4} style={{ color: '#888', padding: 12 }}>This folder is empty.</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="winos-status"><span>{rows.length} item(s)</span><span>{msg}</span></div>
    </div>
  )
}
