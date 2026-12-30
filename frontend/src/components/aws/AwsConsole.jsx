import { useDialogProps } from '../../hooks/useDialogProps'
import { useState, useEffect } from 'react'
import { Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { useAwsStore } from './store/awsStore'
import { Flash } from './ui/primitives'
import TopNav from './layout/TopNav'
import LeftNav from './layout/LeftNav'
import CloudShell from './layout/CloudShell'
import { SERVICE_KEYS } from './layout/serviceNav'
import '../../styles/aws-sim.css'

import ConsoleHome from './pages/ConsoleHome'
import ManagedCluster from './ManagedCluster'
import Ec2Dashboard from './pages/ec2/Ec2Dashboard'
import InstanceList from './pages/ec2/InstanceList'
import InstanceDetail from './pages/ec2/InstanceDetail'
import LaunchWizard from './pages/ec2/LaunchWizard'
import { SecurityGroupList, KeyPairList, VolumeList, ElasticIpList, AmiList } from './pages/ec2/Ec2Lists'
import { BucketList, BucketDetail } from './pages/s3/S3Pages'
import { IamDashboard, UserList, GroupList, RoleList, PolicyList } from './pages/iam/IamPages'
import { NetworkAclDetail, RouteTableDetail, ReachabilityAnalyzer } from './pages/vpc/VpcLabPages'
import { UserDetail, GroupDetail, RoleDetail, PolicySimulator } from './pages/iam/IamLabPages'
import { VpcDashboard, VpcList, SubnetList, RouteTableList, InternetGatewayList, NetworkAclList, NatGatewayList } from './pages/vpc/VpcPages'
import { CloudWatchOverview, AlarmList, AlarmDetail, MetricsExplorer, DashboardList } from './pages/cloudwatch/CloudWatchPages'
import { BillingDashboard, GenericResourceDetail, GenericResourceList, GenericServiceHome } from './pages/generic/GenericServicePages'
import SettingsPage from './pages/SettingsPage'
import SecurityGroupDetail from './pages/ec2/SecurityGroupDetail'
import Snapshots from './pages/ec2/Snapshots'
import { LoadBalancerList, LoadBalancerDetail, TargetGroupList, TargetGroupDetail } from './pages/ec2/LoadBalancing'
import { AutoScalingGroupList, AutoScalingGroupDetail } from './pages/ec2/AutoScaling'
import { RdsList, RdsCreate, RdsDetail } from './pages/rds/RdsPages'
import { LambdaList, LambdaCreate, LambdaDetail } from './pages/lambda/LambdaPages'
import { DynamoDbList, DynamoDbCreate, DynamoDbDetail } from './pages/dynamodb/DynamoDbPages'
import { CfnList, CfnCreate, CfnDetail } from './pages/cloudformation/CfnPages'
import { mouseOnly, pressable } from '../../utils/a11y'

// Which service the URL belongs to (drives the left nav).
function serviceFromPath(pathname) {
  const m = pathname.match(/\/aws-sim\/([^/]+)/)
  if (!m) return null
  const seg = m[1]
  if (SERVICE_KEYS.includes(seg)) return seg
  return null
}

export default function AwsConsole({ embedded = false }) {
  const location = useLocation()
  const darkMode = useAwsStore((s) => s.darkMode)
  const flash = useAwsStore((s) => s.flash) || []
  const dismissFlash = useAwsStore((s) => s.dismissFlash)
  const managedK8s = useAwsStore((s) => s.managedK8s)
  const managedK8sCall = useAwsStore((s) => s.managedK8sCall)
  const refreshLab = useAwsStore((s) => s.refreshLab)
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [cloudShellOpen, setCloudShellOpen] = useState(false)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const shortcutsDialog = useDialogProps('Keyboard shortcuts', () => setShowShortcuts(false), showShortcuts)

  const service = serviceFromPath(location.pathname)
  const rootClass = `aws-sim ${darkMode ? 'aws-dark' : ''}${embedded ? ' aws-embedded' : ''}`
  const rootStyle = embedded
    ? { height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden' }
    : { height: '100vh', display: 'flex', flexDirection: 'column', overflow: 'hidden' }

  // Global keyboard shortcuts. Alt+S / "/" focus search (handled in TopNav).
  // Here: "?" toggles the shortcut reference; Escape closes overlays.
  useEffect(() => {
    const onKey = (e) => {
      const tag = document.activeElement?.tagName
      const typing = tag === 'INPUT' || tag === 'TEXTAREA' || document.activeElement?.isContentEditable
      if (e.key === '?' && !typing) { e.preventDefault(); setShowShortcuts((o) => !o) }
      else if (e.key === 'Escape') {
        if (showShortcuts) setShowShortcuts(false)
        else if (cloudShellOpen) setCloudShellOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [cloudShellOpen, showShortcuts])

  return (
    <div className={rootClass} style={rootStyle}>
      <div data-testid="aws-sim-banner" role="note"
        style={{ background: '#fff3cd', color: '#4d3b00', fontSize: 12, padding: '3px 12px', textAlign: 'center', borderBottom: '1px solid #e6c85c', flexShrink: 0 }}>
        <strong>Simulated AWS.</strong> This is FixitLab&apos;s training model of the AWS console and CLI. It is not connected to a real AWS account: nothing here calls AWS or costs money.
      </div>
      <TopNav onToggleSidebar={() => setSidebarOpen((o) => !o)} onToggleCloudShell={() => setCloudShellOpen((o) => !o)} />
      <div className="aws-sim-body">
        {service && sidebarOpen && <LeftNav service={service} />}
        <div className="aws-sim-main" style={{ paddingBottom: cloudShellOpen ? 340 : 0 }}>
          {flash.length > 0 && (
            <div style={{ padding: '12px 20px 0' }}><Flash items={flash} onDismiss={dismissFlash} /></div>
          )}
          {managedK8s && service === 'eks' ? (
            <ManagedCluster managed={managedK8s} onAction={managedK8sCall} onRefresh={() => refreshLab()} />
          ) : (
          <Routes>
            <Route index element={<Navigate to="console/home" replace />} />
            <Route path="console/home" element={<ConsoleHome />} />
            <Route path="console/settings" element={<SettingsPage />} />

            <Route path="ec2/home" element={<Ec2Dashboard />} />
            <Route path="ec2/instances" element={<InstanceList />} />
            <Route path="ec2/instances/:id" element={<InstanceDetail />} />
            <Route path="ec2/launch" element={<LaunchWizard />} />
            <Route path="ec2/amis" element={<AmiList />} />
            <Route path="ec2/volumes" element={<VolumeList />} />
            <Route path="ec2/snapshots" element={<Snapshots />} />
            <Route path="ec2/security-groups" element={<SecurityGroupList />} />
            <Route path="ec2/security-groups/:id" element={<SecurityGroupDetail />} />
            <Route path="ec2/elastic-ips" element={<ElasticIpList />} />
            <Route path="ec2/key-pairs" element={<KeyPairList />} />
            <Route path="ec2/load-balancers" element={<LoadBalancerList />} />
            <Route path="ec2/load-balancers/:id" element={<LoadBalancerDetail />} />
            <Route path="ec2/target-groups" element={<TargetGroupList />} />
            <Route path="ec2/target-groups/:id" element={<TargetGroupDetail />} />
            <Route path="ec2/auto-scaling-groups" element={<AutoScalingGroupList />} />
            <Route path="ec2/auto-scaling-groups/:id" element={<AutoScalingGroupDetail />} />

            <Route path="s3" element={<BucketList />} />
            <Route path="s3/buckets/:name" element={<BucketDetail />} />

            <Route path="iam/home" element={<IamDashboard />} />
            <Route path="iam/users" element={<UserList />} />
            <Route path="iam/users/:name" element={<UserDetail />} />
            <Route path="iam/groups" element={<GroupList />} />
            <Route path="iam/groups/:name" element={<GroupDetail />} />
            <Route path="iam/roles" element={<RoleList />} />
            <Route path="iam/roles/:name" element={<RoleDetail />} />
            <Route path="iam/simulator" element={<PolicySimulator />} />
            <Route path="iam/policies" element={<PolicyList />} />

            <Route path="vpc/home" element={<VpcDashboard />} />
            <Route path="vpc/vpcs" element={<VpcList />} />
            <Route path="vpc/subnets" element={<SubnetList />} />
            <Route path="vpc/route-tables" element={<RouteTableList />} />
            <Route path="vpc/route-tables/:id" element={<RouteTableDetail />} />
            <Route path="vpc/reachability-analyzer" element={<ReachabilityAnalyzer />} />
            <Route path="vpc/internet-gateways" element={<InternetGatewayList />} />
            <Route path="vpc/nat-gateways" element={<NatGatewayList />} />
            <Route path="vpc/network-acls" element={<NetworkAclList />} />
            <Route path="vpc/network-acls/:id" element={<NetworkAclDetail />} />
            <Route path="vpc/security-groups" element={<SecurityGroupList />} />

            <Route path="cloudwatch/home" element={<CloudWatchOverview />} />
            <Route path="cloudwatch/alarms" element={<AlarmList />} />
            <Route path="cloudwatch/alarms/:name" element={<AlarmDetail />} />
            <Route path="cloudwatch/metrics" element={<MetricsExplorer />} />
            <Route path="cloudwatch/dashboards" element={<DashboardList />} />

            {/* Bespoke service consoles — must precede the generic catch-all below */}
            <Route path="rds/databases" element={<RdsList />} />
            <Route path="rds/databases/create" element={<RdsCreate />} />
            <Route path="rds/databases/:id" element={<RdsDetail />} />
            <Route path="lambda/functions" element={<LambdaList />} />
            <Route path="lambda/functions/create" element={<LambdaCreate />} />
            <Route path="lambda/functions/:id" element={<LambdaDetail />} />
            <Route path="dynamodb/tables" element={<DynamoDbList />} />
            <Route path="dynamodb/tables/create" element={<DynamoDbCreate />} />
            <Route path="dynamodb/tables/:id" element={<DynamoDbDetail />} />
            <Route path="cloudformation/stacks" element={<CfnList />} />
            <Route path="cloudformation/stacks/create" element={<CfnCreate />} />
            <Route path="cloudformation/stacks/:id" element={<CfnDetail />} />

            <Route path="billing/home" element={<BillingDashboard />} />
            <Route path=":service/home" element={<GenericServiceHome />} />
            <Route path=":service/:resource" element={<GenericResourceList />} />
            <Route path=":service/:resource/:id" element={<GenericResourceDetail />} />

            <Route path="*" element={<Navigate to="console/home" replace />} />
          </Routes>
          )}
          <footer style={{ padding: '16px 20px', borderTop: '1px solid var(--aws-border-light)', fontSize: 12, color: 'var(--aws-text-secondary)', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
            <span>FixitLab simulated AWS console: a training model, not Amazon Web Services. AWS and service names belong to their owners.</span>
            <span style={{ display: 'flex', gap: 16 }}>
              <span style={{ cursor: 'pointer' }} {...pressable(() => setShowShortcuts(true))}>Keyboard shortcuts (?)</span>
            </span>
          </footer>
        </div>
      </div>
      {cloudShellOpen && <CloudShell onClose={() => setCloudShellOpen(false)} />}
      {showShortcuts && (
        <div {...mouseOnly(() => setShowShortcuts(false))} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.5)', zIndex: 1500, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div {...shortcutsDialog} {...mouseOnly((e) => e.stopPropagation())} style={{ background: 'var(--aws-content-bg)', color: 'var(--aws-text-primary)', borderRadius: 6, padding: 24, width: 420, maxWidth: '90vw', boxShadow: 'var(--aws-shadow-lg)' }}>
            <h2 style={{ marginTop: 0 }}>Keyboard shortcuts</h2>
            {[
              ['/', 'Focus global search'],
              ['Alt + S', 'Focus global search'],
              ['?', 'Toggle this shortcut reference'],
              ['Esc', 'Close menus, dialogs, CloudShell'],
            ].map(([k, d]) => (
              <div key={k} style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderBottom: '1px solid var(--aws-border-light)' }}>
                <kbd style={{ fontFamily: 'var(--aws-font-mono)', background: 'var(--aws-page-bg)', padding: '2px 8px', borderRadius: 4, border: '1px solid var(--aws-border)' }}>{k}</kbd>
                <span>{d}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
