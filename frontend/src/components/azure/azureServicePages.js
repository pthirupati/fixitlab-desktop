/* The pages of the services behind `svc_cli`: what each lists and which command each control sends. */

const list = (v) => v || []
const of = (r) => ['-g', r.resourceGroup, '-n', r.name]

export const AZURE_SERVICE_NAV = [
  ['appgw', 'Application gateways'], ['expressroute', 'ExpressRoute'], ['frontdoor', 'Front Door'], ['vwan', 'Virtual WANs'],
  ['siterecovery', 'Site Recovery'], ['arc', 'Azure Arc'], ['redis', 'Cache for Redis'], ['postgres', 'PostgreSQL servers'],
]

export function azureServicePage(nav, st) {
  const svc = st.svc || {}
  const rg = st.resource_groups?.[0]?.name || 'rg-fixitlab-prod'
  const name = (value) => ({ name: 'name', label: 'Name', value })
  const pages = {
    appgw: () => ({
      title: 'Application gateways',
      intro: 'A gateway needs a subnet of its own and a public IP address that nothing else uses.',
      tables: [{ title: 'Gateways', rows: list(svc.gateways).map((g) => ({ ...g, servers: g.backendAddressPools.flatMap((p) => p.servers) })),
        columns: [['name', 'Name'], ['sku', 'SKU'], ['servers', 'Backend servers'], ['operationalState', 'State']],
        actions: [
          { label: 'Backend health', tokens: (r) => ['network', 'application-gateway', 'show-backend-health', ...of(r)] },
          { label: 'Stop', show: (r) => r.operationalState === 'Running', tokens: (r) => ['network', 'application-gateway', 'stop', ...of(r)] },
          { label: 'Start', show: (r) => r.operationalState === 'Stopped', tokens: (r) => ['network', 'application-gateway', 'start', ...of(r)] },
        ] }],
      forms: [{ title: 'Create gateway', fields: [name('agw-web'), { name: 'vnet', label: 'Virtual network', value: list(st.vnets)[0]?.name || '' },
        { name: 'subnet', label: 'Subnet', value: 'snet-agw' }, { name: 'pip', label: 'Public IP', value: '' }, { name: 'server', label: 'Backend IP', value: list(st.vms)[0]?.private_ip || '' }],
        tokens: (v) => ['network', 'application-gateway', 'create', '-g', rg, '-n', v.name, '--vnet-name', v.vnet, '--subnet', v.subnet,
          '--public-ip-address', v.pip, '--priority', '100', '--servers', v.server] }],
    }),
    expressroute: () => ({
      title: 'ExpressRoute circuits',
      tables: [{ title: 'Circuits', rows: list(svc.circuits), columns: [['name', 'Name'], ['serviceProviderName', 'Provider'], ['bandwidthInMbps', 'Mbps'], ['serviceProviderProvisioningState', 'Provider state']],
        actions: [{ label: 'Peerings', tokens: (r) => ['network', 'express-route', 'peering', 'list', '-g', r.resourceGroup, '--circuit-name', r.name] }] }],
      forms: [{ title: 'Create circuit', fields: [name('er-dr'), { name: 'mbps', label: 'Mbps', value: '200' }],
        tokens: (v) => ['network', 'express-route', 'create', '-g', rg, '-n', v.name, '--bandwidth', v.mbps, '--provider', 'Equinix', '--peering-location', 'Washington DC'] }],
    }),
    frontdoor: () => ({
      title: 'Front Door (Standard and Premium)',
      tables: [{ title: 'Profiles', rows: list(svc.afd_profiles).map((p) => ({ ...p, endpointNames: p.endpoints.map((e) => e.hostName), groups: p.originGroups.map((g) => g.name) })),
        columns: [['name', 'Name'], ['sku', 'SKU'], ['endpointNames', 'Endpoints'], ['groups', 'Origin groups']],
        actions: [{ label: 'Add endpoint', show: (r) => !r.endpoints.length, tokens: (r) => ['afd', 'endpoint', 'create', '-g', r.resourceGroup, '--profile-name', r.name, '--endpoint-name', `${r.name}-web`] }] }],
      forms: [{ title: 'Create profile', fields: [name('afd-web'), { name: 'sku', label: 'SKU', options: ['Standard_AzureFrontDoor', 'Premium_AzureFrontDoor'] }],
        tokens: (v) => ['afd', 'profile', 'create', '-g', rg, '--profile-name', v.name, '--sku', v.sku] }],
    }),
    vwan: () => ({
      title: 'Virtual WANs',
      tables: [
        { title: 'Virtual WANs', rows: list(svc.vwans), columns: [['name', 'Name'], ['type', 'Type'], ['location', 'Region']] },
        { title: 'Virtual hubs', rows: list(svc.vhubs).map((h) => ({ ...h, vnets: h.connections.map((c) => c.remoteVirtualNetwork) })),
          columns: [['name', 'Name'], ['virtualWan', 'Virtual WAN'], ['addressPrefix', 'Address prefix'], ['vnets', 'Connected networks']],
          actions: [{ label: 'Connect network', show: (r) => !r.connections.length, tokens: (r) => ['network', 'vhub', 'connection', 'create', '-g', r.resourceGroup, '-n', `${r.name}-conn`, '--vhub-name', r.name, '--remote-vnet', list(st.vnets)[0]?.name || ''] }] },
      ],
      forms: [
        { title: 'Create virtual WAN', fields: [name('vwan-corp')], tokens: (v) => ['network', 'vwan', 'create', '-g', rg, '-n', v.name] },
        { title: 'Create hub', fields: [name('hub-eastus'), { name: 'wan', label: 'Virtual WAN', value: 'vwan-corp' }, { name: 'prefix', label: 'Address prefix', value: '10.200.0.0/24' }],
          tokens: (v) => ['network', 'vhub', 'create', '-g', rg, '-n', v.name, '--vwan', v.wan, '--address-prefix', v.prefix] },
      ],
    }),
    siterecovery: () => {
      const item = (r) => ['-g', r.resourceGroup, '--vault-name', r.vault, '--fabric-name', r.fabric, '--protection-container', r.container, '-n', r.name]
      const action = (label, verb, operation) => ({ label, show: (r) => r.allowedOperations.includes(operation), tokens: (r) => ['site-recovery', 'protected-item', verb, ...item(r)] })
      return {
        title: 'Site Recovery',
        tables: [{ title: 'Replicated items', rows: list(svc.recovery), columns: [['name', 'Name'], ['protectionState', 'Protection state'], ['replicationHealth', 'Health'], ['activeLocation', 'Running in']],
          actions: [action('Planned failover', 'planned-failover', 'PlannedFailover'), action('Failover', 'unplanned-failover', 'UnplannedFailover'),
            action('Commit', 'failover-commit', 'Commit'), action('Re-protect', 'reprotect', 'Reprotect')] }],
      }
    },
    arc: () => ({
      title: 'Azure Arc servers',
      tables: [{ title: 'Machines', rows: list(svc.machines).map((m) => ({ ...m, extensionNames: m.extensions.map((e) => e.name) })),
        columns: [['name', 'Name'], ['status', 'Status'], ['osName', 'OS'], ['agentVersion', 'Agent'], ['extensionNames', 'Extensions']],
        actions: [{ label: 'Install monitor agent', tokens: (r) => ['connectedmachine', 'extension', 'create', '-g', r.resourceGroup, '-n', 'AzureMonitorAgent', '--machine-name', r.name,
          '--publisher', 'Microsoft.Azure.Monitor', '--type', r.osName === 'windows' ? 'AzureMonitorWindowsAgent' : 'AzureMonitorLinuxAgent', '--location', r.location] }] }],
    }),
    redis: () => ({
      title: 'Azure Cache for Redis',
      tables: [{ title: 'Caches', rows: list(svc.redis), columns: [['name', 'Name'], ['sku', 'SKU'], ['vmSize', 'Size'], ['hostName', 'Host name']],
        actions: [
          { label: 'Reboot', tokens: (r) => ['redis', 'force-reboot', ...of(r), '--reboot-type', 'PrimaryNode'] },
          { label: 'Delete', tokens: (r) => ['redis', 'delete', ...of(r), '--yes'] },
        ] }],
      forms: [{ title: 'Create cache', fields: [name('cache-web'), { name: 'sku', label: 'SKU', options: ['Basic', 'Standard', 'Premium'] }, { name: 'size', label: 'Size', value: 'c0' }],
        tokens: (v) => ['redis', 'create', '-g', rg, '-n', v.name, '-l', 'eastus', '--sku', v.sku, '--vm-size', v.size] }],
    }),
    postgres: () => ({
      title: 'PostgreSQL flexible servers',
      tables: [{ title: 'Servers', rows: list(svc.postgres).map((s) => ({ ...s, rules: s.firewallRules.map((f) => f.name) })),
        columns: [['name', 'Name'], ['version', 'Version'], ['skuName', 'SKU'], ['storageSizeGb', 'Storage (GB)'], ['highAvailability', 'HA'], ['rules', 'Firewall rules'], ['state', 'State']],
        actions: [
          { label: 'Stop', show: (r) => r.state === 'Ready', tokens: (r) => ['postgres', 'flexible-server', 'stop', ...of(r)] },
          { label: 'Start', show: (r) => r.state === 'Stopped', tokens: (r) => ['postgres', 'flexible-server', 'start', ...of(r)] },
          { label: 'Delete', tokens: (r) => ['postgres', 'flexible-server', 'delete', ...of(r), '--yes'] },
        ] }],
      forms: [{ title: 'Create server', fields: [name('pg-app'), { name: 'tier', label: 'Tier', options: ['GeneralPurpose', 'Burstable', 'MemoryOptimized'] }],
        tokens: (v) => ['postgres', 'flexible-server', 'create', '-g', rg, '-n', v.name, '--tier', v.tier, '--public-access', 'None'] }],
    }),
  }
  return pages[nav]?.() || null
}
