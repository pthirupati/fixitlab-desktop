import api from './client'
import { forgetDirectoryAccount } from './directoryAccount'

// Thin client for the server-authoritative Azure Portal engine (backend
// apps/vmware_sim/azure_engine.py, routes under /vmware/azure/...). The
// frontend never keeps its own copy of VM/NSG/disk state -- every action
// round-trips to the backend and the returned `state` is what gets rendered,
// so the portal and the lab terminal can never drift out of sync.
const base = (sessionId) => `/vmware/azure/sessions/${sessionId}`

export const azureApi = {
  getState(sessionId, scenarioSlug = '') {
    const q = scenarioSlug ? `?scenario=${encodeURIComponent(scenarioSlug)}` : ''
    return api.get(`${base(sessionId)}${q}`, { silentError: true }).then((r) => r.data)
  },
  action(sessionId, action, payload = {}) {
    return api.post(`${base(sessionId)}/action/`, { action, payload }).then((r) => r.data)
  },
  release(sessionId) {
    return api.post(`${base(sessionId)}/release/`, {}).then((r) => r.data)
  },
  login(sessionId) {
    forgetDirectoryAccount('azure', sessionId)
    return azureApi.action(sessionId, 'login', { user: 'admin@fixitlab.onmicrosoft.com' })
  },
  startVm(sessionId, vmName) {
    return azureApi.action(sessionId, 'start_vm', { vm_name: vmName })
  },
  stopVm(sessionId, vmName) {
    return azureApi.action(sessionId, 'stop_vm', { vm_name: vmName })
  },
  restartVm(sessionId, vmName) {
    return azureApi.action(sessionId, 'restart_vm', { vm_name: vmName })
  },
  resizeVm(sessionId, vmName, size) {
    return azureApi.action(sessionId, 'resize_vm', { vm_name: vmName, size })
  },
  addNsgRule(sessionId, nsgName, rule) {
    return azureApi.action(sessionId, 'add_nsg_rule', { nsg_name: nsgName, ...rule })
  },
  removeNsgRule(sessionId, nsgName, name) {
    return azureApi.action(sessionId, 'remove_nsg_rule', { nsg_name: nsgName, name })
  },
  attachDisk(sessionId, vmName, diskName, opts = {}) {
    return azureApi.action(sessionId, 'attach_disk', { vm_name: vmName, disk_name: diskName, ...opts })
  },
  deleteDisk(sessionId, diskName) {
    return azureApi.action(sessionId, 'delete_disk', { disk_name: diskName })
  },
  detachDisk(sessionId, diskName) {
    return azureApi.action(sessionId, 'detach_disk', { disk_name: diskName })
  },
  createDisk(sessionId, name, sizeGb, sku = 'Standard_SSD_LRS', opts = {}) {
    return azureApi.action(sessionId, 'create_disk', { name, size_gb: sizeGb, sku, ...opts })
  },
  createVm(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_vm', payload)
  },
  deleteVm(sessionId, vmName) {
    return azureApi.action(sessionId, 'delete_vm', { name: vmName, vm_name: vmName })
  },
  createResourceGroup(sessionId, name, location = 'eastus') {
    return azureApi.action(sessionId, 'create_resource_group', { name, location })
  },
  createStorageAccount(sessionId, name, opts = {}) {
    return azureApi.action(sessionId, 'create_storage_account', { name, ...opts })
  },
  createBlobContainer(sessionId, account, name) {
    return azureApi.action(sessionId, 'create_blob_container', { account, name })
  },
  setSecret(sessionId, vault, name, contentType = 'text') {
    return azureApi.action(sessionId, 'set_secret', { vault, name, content_type: contentType })
  },
  importCertificate(sessionId, vault, name, expires = '2028-01-01') {
    return azureApi.action(sessionId, 'import_certificate', { vault, name, expires })
  },
  assignRole(sessionId, principal, role, scope) {
    return azureApi.action(sessionId, 'assign_role', { principal, role, scope })
  },
  removeRoleAssignment(sessionId, id) {
    return azureApi.action(sessionId, 'remove_role_assignment', { id })
  },
  createLbRule(sessionId, lb, rule) {
    return azureApi.action(sessionId, 'create_load_balancer_rule', { lb, ...rule })
  },
  createSubnet(sessionId, vnet, name, addressPrefix) {
    return azureApi.action(sessionId, 'create_subnet', {
      vnet, name, address_prefix: addressPrefix,
    })
  },
  createNsg(sessionId, name) {
    return azureApi.action(sessionId, 'create_nsg', { name })
  },
  createVnet(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_vnet', payload)
  },
  snapshotDisk(sessionId, diskName, name) {
    return azureApi.action(sessionId, 'snapshot_disk', { disk_name: diskName, name })
  },
  createVmss(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_vmss', payload)
  },
  scaleVmss(sessionId, name, capacity) {
    return azureApi.action(sessionId, 'scale_vmss', { name, capacity })
  },
  createWebApp(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_web_app', payload)
  },
  createAppServicePlan(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_app_service_plan', payload)
  },
  swapWebSlots(sessionId, name) {
    return azureApi.action(sessionId, 'swap_web_slots', { name })
  },
  createFunctionApp(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_function_app', payload)
  },
  createFunction(sessionId, app, payload = {}) {
    return azureApi.action(sessionId, 'create_function', { app, ...payload })
  },
  createContainerApp(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_container_app', payload)
  },
  createContainerAppsEnv(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_container_apps_env', payload)
  },
  createAksCluster(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_aks_cluster', payload)
  },
  scaleAksNodePool(sessionId, cluster, nodePool, count) {
    return azureApi.action(sessionId, 'scale_aks_node_pool', { cluster, node_pool: nodePool, count })
  },
  createFirewallRule(sessionId, firewall, rule = {}) {
    return azureApi.action(sessionId, 'create_firewall_rule', { firewall, ...rule })
  },
  createFirewall(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_firewall', payload)
  },
  createCosmosItem(sessionId, account, database, container) {
    return azureApi.action(sessionId, 'create_cosmos_item', { account, database, container })
  },
  createCosmosAccount(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_cosmos_account', payload)
  },
  sentinelUpdateIncident(sessionId, incidentId, status) {
    return azureApi.action(sessionId, 'sentinel_update_incident', { incident_id: incidentId, status })
  },
  toggleSentinelAnalyticsRule(sessionId, name, enabled) {
    return azureApi.action(sessionId, 'toggle_sentinel_analytics_rule', {
      name,
      ...(enabled === undefined ? {} : { enabled }),
    })
  },
  entraInviteUser(sessionId, upn, opts = {}) {
    return azureApi.action(sessionId, 'entra_invite_user', { upn, ...opts })
  },
  createAppRegistration(sessionId, name) {
    return azureApi.action(sessionId, 'create_app_registration', { name })
  },
  createEntraGroup(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_entra_group', payload)
  },
  toggleConditionalAccess(sessionId, name, state) {
    return azureApi.action(sessionId, 'toggle_conditional_access', { name, state })
  },
  createVpnGateway(sessionId, name, opts = {}) {
    return azureApi.action(sessionId, 'create_vpn_gateway', { name, ...opts })
  },
  createLoadBalancer(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_load_balancer', payload)
  },
  createPublicIp(sessionId, payload = {}) {
    return azureApi.action(sessionId, 'create_public_ip', payload)
  },
  // Graded labs: Cloud Shell sends the raw `az` line, the engine parses it and changes the same state as the portal.
  azCli(sessionId, command) {
    return azureApi.action(sessionId, 'az_cli', { command })
  },
  deallocateVm(sessionId, vmName) {
    return azureApi.action(sessionId, 'deallocate_vm', { vm_name: vmName })
  },
  resizeDisk(sessionId, diskName, sizeGb) {
    return azureApi.action(sessionId, 'resize_disk', { disk_name: diskName, size_gb: sizeGb })
  },
  updateNsgRule(sessionId, nsgName, name, fields = {}) {
    return azureApi.action(sessionId, 'update_nsg_rule', { nsg_name: nsgName, name, ...fields })
  },
  associateNsg(sessionId, target) {
    return azureApi.action(sessionId, 'associate_nsg', target)
  },
  updateSubnet(sessionId, payload) {
    return azureApi.action(sessionId, 'update_subnet', payload)
  },
  createPeering(sessionId, payload) {
    return azureApi.action(sessionId, 'create_peering', payload)
  },
  deletePeering(sessionId, vnet, name) {
    return azureApi.action(sessionId, 'delete_peering', { vnet, name })
  },
  createRouteTable(sessionId, name) {
    return azureApi.action(sessionId, 'create_route_table', { name })
  },
  addRoute(sessionId, payload) {
    return azureApi.action(sessionId, 'add_route', payload)
  },
  deleteRoute(sessionId, routeTable, name) {
    return azureApi.action(sessionId, 'delete_route', { route_table: routeTable, name })
  },
  ipFlowVerify(sessionId, payload) {
    return azureApi.action(sessionId, 'ip_flow_verify', payload)
  },
  testConnectivity(sessionId, payload) {
    return azureApi.action(sessionId, 'test_connectivity', payload)
  },
  nextHop(sessionId, vmName, destIp) {
    return azureApi.action(sessionId, 'next_hop_query', { vm_name: vmName, dest_ip: destIp })
  },
  effectiveRoutes(sessionId, vmName) {
    return azureApi.action(sessionId, 'effective_routes_query', { vm_name: vmName })
  },
  updateStorage(sessionId, account, fields) {
    return azureApi.action(sessionId, 'update_storage', { account, ...fields })
  },
  storageNetworkRule(sessionId, payload) {
    return azureApi.action(sessionId, 'storage_network_rule', payload)
  },
  generateSas(sessionId, payload) {
    return azureApi.action(sessionId, 'generate_sas', payload)
  },
  storageProbe(sessionId, payload) {
    return azureApi.action(sessionId, 'storage_probe', payload)
  },
  updateKeyvault(sessionId, vault, rbacAuthorization) {
    return azureApi.action(sessionId, 'update_keyvault', { vault, rbac_authorization: rbacAuthorization })
  },
  kvSetPolicy(sessionId, vault, principal, secretPermissions) {
    return azureApi.action(sessionId, 'kv_set_policy', { vault, principal, secret_permissions: secretPermissions })
  },
  kvDeletePolicy(sessionId, vault, principal) {
    return azureApi.action(sessionId, 'kv_delete_policy', { vault, principal })
  },
  kvProbe(sessionId, vault, principal, operation = 'getSecret') {
    return azureApi.action(sessionId, 'kv_probe', { vault, principal, operation })
  },
  checkAccess(sessionId, payload) {
    return azureApi.action(sessionId, 'check_access', payload)
  },
  setAppSettings(sessionId, app, settings, remove = []) {
    return azureApi.action(sessionId, 'set_app_settings', { app, settings, remove })
  },
  updateWebApp(sessionId, name, fields) {
    return azureApi.action(sessionId, 'update_web_app', { name, ...fields })
  },
  restartApp(sessionId, app) {
    return azureApi.action(sessionId, 'restart_app', { app })
  },
  appProbe(sessionId, app, scheme = 'https') {
    return azureApi.action(sessionId, 'app_probe', { app, scheme })
  },
  appLogs(sessionId, app) {
    return azureApi.action(sessionId, 'app_logs', { app })
  },
  updateAlertRule(sessionId, name, fields) {
    return azureApi.action(sessionId, 'update_alert_rule', { name, ...fields })
  },
  updateActionGroup(sessionId, name, fields) {
    return azureApi.action(sessionId, 'update_action_group', { name, ...fields })
  },
  associatePublicIp(sessionId, pipName, vmName) {
    return azureApi.action(sessionId, 'associate_public_ip', { name: pipName, vm_name: vmName })
  },
  disassociatePublicIp(sessionId, pipName) {
    return azureApi.action(sessionId, 'disassociate_public_ip', { name: pipName })
  },
}

export default azureApi
