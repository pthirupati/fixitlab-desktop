/**
 * Which screen a lab opens. LabRunner renders what this returns, and backend/tests/test_lab_screens.py runs it over the
 * whole catalogue and compares it with what each lab's grader needs. Plain module (no JSX, no stores): Node loads it.
 */
import {
  COMPANION_KINDS,
  resolvePrimarySimFromConsoles,
  consolesInclude,
  normalizeConsoles,
  hasDedicatedConsoleSlug,
  isKubernetesVmwareScenario,
  managedCloudOf,
  companionChipsFromConsoles,
  isTerminalOnlyLab,
} from './scenarioConsoles.js'
import { scenarioTagHaystack } from './scenarioTags.js'
import { isTerraformLab } from './iacFlavor.js'
import { canOpenCompanionConsole, userHasTechAccess } from './techAccess.js'
import { isPromptPlaygroundLab } from '../components/promptlab/promptLabKind.js'

function crossTechConsoles(scenario) {
  return Array.isArray(scenario?.crosstech_consoles) ? scenario.crosstech_consoles : []
}

/** A pure VMware lab leaves the lab page for the vSphere UI (a cross-technology or terminal-only one does not). */
export function opensVmwareApp(scenario) {
  const terminalKept = Boolean(scenario?.cross_technology) || crossTechConsoles(scenario).length > 0
    || isTerminalOnlyLab(scenario) || normalizeConsoles(scenario?.consoles)[0] === 'terminal'
  return !terminalKept && (scenario?.simulation_type === 'vmware' || scenario?.technology?.slug === 'vmware')
}

/** The companion console that opens by itself over the lab screen: 'vyos', 'packer', 'awx' or null. */
export function autoOpenCompanion(scenario, { awxIsPrimary = false } = {}) {
  if (!scenario) return null
  const hay = `${scenario.slug || ''} ${scenario.title || ''} ${scenario.topic || ''}`.toLowerCase()
  if (consolesInclude(scenario.consoles, 'vyos') || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)) return 'vyos'
  if (consolesInclude(scenario.consoles, 'packer') || /packer|image[-_]?factory|imagedev/.test(hay)) return 'packer'
  // ai-infra image labs that only name cloud-init and the like in their text.
  if (scenario.technology?.slug?.toLowerCase() === 'ai-infra' && /libguestfs|cloud-init|e2e-image|gpu-image/.test(hay)) {
    return 'packer'
  }
  if (crossTechConsoles(scenario).length || awxIsPrimary) return null // CrossTechConsoles offers them
  // A lab that lists its consoles opens AWX by itself only when AWX comes first; otherwise it has a chip.
  const listed = normalizeConsoles(scenario.consoles)
  const awx = listed.length ? ['awx', 'ansible'].includes(listed[0]) : /(?:^|[-_/])awx(?:[-_/]|$)/.test(hay)
  return awx ? 'awx' : null
}

export { COMPANION_KINDS }

export function resolveLabSurface(scenario, { techSubs = null, session = null, sessionId = '' } = {}) {
  // Cross-technology labs (shared server in both VMware + terminal) open the Linux
  // terminal but expose an "Open VMware" link so the hypervisor-side step can be
  // performed in the SAME lab session.
  const ticketConsoles = crossTechConsoles(scenario)
  // Such a lab has its own console list, so none of the single-console or companion heuristics below apply to it.
  const hasTicketConsoles = ticketConsoles.length > 0
  // A terminal-only lab takes none of the console heuristics either, whatever its technology or slug says.
  const isCrossTech = Boolean(scenario?.cross_technology) || hasTicketConsoles || isTerminalOnlyLab(scenario)
  // Prefer YAML/API consoles when present; empty → keep slug heuristics below.
  const consolesKind = !isCrossTech ? resolvePrimarySimFromConsoles(scenario?.consoles) : null
  const isVmwareLab = !isCrossTech && (
    consolesKind === 'vmware'
    || (!consolesKind && (
      scenario?.technology?.slug === 'vmware'
      || scenario?.simulation_type === 'vmware'
    ))
  )
  // Monitoring labs (Grafana + Prometheus) open the in-app observability
  // simulator inline (login gate → dashboards/panels/alerts + PromQL), the same
  // way prompt/coding labs open their own surface. No dedicated route needed.
  const monitoringSimType = ['grafana', 'prometheus', 'monitoring', 'opentelemetry'].includes(scenario?.simulation_type)
  const monitoringTech = ['grafana', 'prometheus', 'opentelemetry'].includes(scenario?.technology?.slug)
  // The lab-session payload carries the LIST serializer of the scenario (no `consoles`), so the slug prefix of the dedicated
  // otel-* / mesh-* console labs must also keep them away from the Monitoring and Kubernetes heuristics below.
  const ownConsoleSlug = hasDedicatedConsoleSlug(scenario)
  const isMonitoringLab = !isCrossTech && !ownConsoleSlug && (
    consolesKind === 'monitoring'
    || (!consolesKind && (monitoringSimType || monitoringTech))
  )
  const monitoringFlavor = (scenario?.simulation_type === 'prometheus' || scenario?.technology?.slug === 'prometheus')
    ? 'prometheus' : 'grafana'
  // Nmap + Wireshark labs open their own in-app simulator inline (target/flags
  // scan builder, packet capture/display filters + follow-stream) — mirroring the
  // Monitoring sim. Keyed on simulation_type or technology slug. No new route.
  const isNmapLab = !isCrossTech && (
    consolesKind === 'nmap'
    || (!consolesKind && (
      scenario?.simulation_type === 'nmap' || scenario?.technology?.slug === 'nmap'
    ))
  )
  const isWiresharkLab = !isCrossTech && (
    consolesKind === 'wireshark'
    || (!consolesKind && (
      scenario?.simulation_type === 'wireshark' || scenario?.technology?.slug === 'wireshark'
    ))
  )
  // OpenTelemetry Collector and service-mesh configuration labs: their own console (config editor + backend/traffic viewers +
  // task checklist). Keyed on the scenario's `consoles` (otel / mesh) or the lab slug prefix; this must win over the Monitoring
  // console (which opentelemetry used to open) and the Kubernetes console (which service-mesh used to open).
  const isOtelLab = !isCrossTech && (consolesKind === 'otel' || (!consolesKind && (scenario?.slug || '').startsWith('otel-')))
  const isMeshLab = !isCrossTech && (consolesKind === 'mesh' || (!consolesKind && (scenario?.slug || '').startsWith('mesh-')))
  // Data Science DASHBOARD labs open the in-app dashboard builder inline (dataset
  // preview + dimension/measure/aggregation/filter/chart pickers + a rendered
  // chart). Keyed ONLY on simulation_type 'data-dashboard' — NOT the technology
  // slug, because data-science also hosts coding_mode labs that must keep opening
  // the code IDE.
  // NB: seed_scenarios historically normalized unknown simulation_type -> 'generic';
  // slug prefix remains a fallback until specialty types are reseeded.
  const isDataDashboardLab = !isCrossTech && (
    consolesKind === 'datadashboard'
    || (!consolesKind && (
      scenario?.simulation_type === 'data-dashboard' || (scenario?.slug || '').startsWith('ds-dashboard-')
    ))
  )
  // AI Agent / Workflow labs open the in-app n8n-style node-graph builder inline
  // (palette → canvas → config panel → Run → execution trace + final output).
  // Keyed ONLY on simulation_type 'ai-agent' — NOT the technology slug, because
  // the ai-ml technology also hosts coding_mode labs that must keep opening the
  // code IDE. Mirrors the data-dashboard detection above.
  const isAgentLab = !isCrossTech && (
    consolesKind === 'agent'
    || (!consolesKind && (
      scenario?.simulation_type === 'ai-agent' || (scenario?.slug || '').startsWith('agent-')
    ))
  )
  // Windows Server GUI labs open the in-app Server Manager / Active Directory /
  // Windows Update / Services simulator inline. Match simulation_type, technology
  // slug, and win-* scenario slugs so every Windows lab opens the GUI mock.
  const isWindowsGuiLab = !isCrossTech && (
    consolesKind === 'windows'
    || (!consolesKind && (
      scenario?.simulation_type === 'windows-server'
      || scenario?.simulation_type === 'windows'
      || scenario?.technology?.slug === 'windows'
      || (scenario?.slug || '').startsWith('win-gui-')
      || (scenario?.slug || '').startsWith('win-')
    ))
  )
  // PeopleSoft labs open the PIA simulator inline. peoplesoft is a dedicated
  // technology with no coding labs, so the slug prefix, sim type, or tech slug
  // all reliably identify it (sim type normalizes to 'generic' in the DB).
  const isPeopleSoftLab = !isCrossTech && (
    consolesKind === 'peoplesoft'
    || (!consolesKind && (
      scenario?.simulation_type === 'peoplesoft'
      || scenario?.technology?.slug === 'peoplesoft'
      || (scenario?.slug || '').startsWith('ps-')
    ))
  )
  // AWX/Tower detection — match the sim type, slug, title, or tags so EVERY
  // AWX-themed lab opens the AWX simulator as primary — but NOT for ai-infra
  // (those keep terminal/MAAS/Packer primary and open AWX as a companion overlay).
  const techSlugLcEarly = (scenario?.technology?.slug || '').toLowerCase()
  const _awxHay = scenarioTagHaystack(scenario)
  const isAwxLab = !isCrossTech && techSlugLcEarly !== 'ai-infra' && (
    consolesKind === 'awx'
    || (!consolesKind && (
      scenario?.simulation_type === 'ansible-awx'
      || techSlugLcEarly === 'ansible-awx'
      || (scenario?.slug || '').startsWith('awx-')
      || (scenario?.slug || '').startsWith('academy-awx-')
      || ((techSlugLcEarly === 'ansible' || techSlugLcEarly === '') && (
        /\bawx\b/.test(_awxHay)
        || /\btower\b/.test(_awxHay)
        || _awxHay.includes('automation controller')
      ))
    ))
  )
  const isTerraformSimLab = !isCrossTech && (
    consolesKind === 'terraform' || (!consolesKind && isTerraformLab(scenario))
  )
  // AWS console heroes (aws-/ec2-/…) use the AWS Console as primary UI.
  // Academy packs (academy-aws-*) grade via the Lab Server terminal FIXED-OK
  // path — keep the terminal primary so learners are not stuck in a console
  // that never satisfies Check Solution.
  const isAwsAcademyLab = (scenario?.slug || '').startsWith('academy-aws-')
  const isAwsLab = !isCrossTech && !isTerraformSimLab && !isAwsAcademyLab && (
    consolesKind === 'aws'
    || (!consolesKind && (
      scenario?.simulation_type === 'aws'
      || scenario?.technology?.slug === 'aws'
      || (scenario?.slug || '').startsWith('aws-')
      || (scenario?.slug || '').startsWith('ec2-')
      || (scenario?.slug || '').startsWith('s3-')
      || (scenario?.slug || '').startsWith('iam-')
    ))
  )
  const techSlugLc = (scenario?.technology?.slug || '').toLowerCase()
  // Packer image-factory labs keep the terminal primary (CVE/MAAS grading) and
  // open a companion HCL workspace IDE — not coding_mode / CodingIDE.
  // Allow cross_technology academy packs (academy-ai-infra-*-integration-packer*).
  const _packerHay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''} ${(scenario?.description || '').slice(0, 400)}`.toLowerCase()
  // AI Infra Image Factory is first-class: Packer IDE for packer/imagedev/cloud-init
  // /gpu-image labs, plus any scenario that lists the packer console.
  const isPackerLab = !isTerraformSimLab && (
    consolesInclude(scenario?.consoles, 'packer')
    || (techSlugLc === 'ai-infra' && /packer|image[-_]?factory|imagedev|libguestfs|cloud-init|e2e-image|gpu-image|boot-resource|custom\/h\d{2,3}/.test(_packerHay))
    || /packer|image[-_]?factory|imagedev/.test(_packerHay)
  )
  // VyOS labs grade via the router CLI in Lab Terminal — do NOT make MAAS the
  // primary GUI (simulation_type is often baremetal for PXE underlay). MAAS/LXD/
  // AWX/DC stay companion overlays with full lab chrome.
  const isVyosLab = (
    consolesInclude(scenario?.consoles, 'vyos')
    || /(?:^|[-_/])vyos(?:[-_/]|$)/i.test(scenario?.slug || '')
    || /\bvyos\b/i.test(`${scenario?.title || ''} ${scenario?.topic || ''}`)
  )
  const isBaremetalGuiLab = !isCrossTech && !isVyosLab && !isPackerLab && (
    consolesKind === 'baremetal'
    || (!consolesKind && (
      scenario?.simulation_type === 'baremetal'
      || techSlugLc === 'baremetal'
      || (scenario?.slug || '').startsWith('academy-baremetal-')
      || (scenario?.slug || '').startsWith('baremetal-')
      || /maas|lxd|lxc|kvm|virsh|ipmi|pxe/.test((scenario?.slug || '').toLowerCase())
    ))
  )
  // Enterprise storage / DC / SOC simulators — each is a dedicated technology
  // (see scenarios/<tech>/technology.yaml) with a matching backend engine under
  // apps/vmware_sim/. Gate on simulation_type OR technology slug OR slug prefix,
  // mirroring every other dedicated-tech sim detection above.
  const isCommvaultLab = !isCrossTech && (
    consolesKind === 'commvault'
    || (!consolesKind && (
      scenario?.simulation_type === 'commvault'
      || scenario?.technology?.slug === 'commvault'
      || (scenario?.slug || '').startsWith('cv-')
      || (scenario?.slug || '').startsWith('commvault-')
      || (scenario?.slug || '').startsWith('academy-commvault-')
    ))
  )
  const isNetappLab = !isCrossTech && (
    consolesKind === 'netapp'
    || (!consolesKind && (
      scenario?.simulation_type === 'netapp'
      || scenario?.technology?.slug === 'netapp'
      || (scenario?.slug || '').startsWith('netapp-')
      || (scenario?.slug || '').startsWith('ontap-')
      || (scenario?.slug || '').startsWith('academy-netapp-')
    ))
  )
  const isDellemcLab = !isCrossTech && (
    consolesKind === 'dellemc'
    || (!consolesKind && (
      scenario?.simulation_type === 'dellemc'
      || scenario?.technology?.slug === 'dellemc'
      || (scenario?.slug || '').startsWith('dellemc-')
      || (scenario?.slug || '').startsWith('powermax-')
      || (scenario?.slug || '').startsWith('academy-dellemc-')
    ))
  )
  const isDatacenterLab = !isCrossTech && (
    consolesKind === 'datacenter'
    || (!consolesKind && (
      scenario?.simulation_type === 'datacenter'
      || scenario?.technology?.slug === 'datacenter'
      || (scenario?.slug || '').startsWith('datacenter-')
      || (scenario?.slug || '').startsWith('dc-')
      || (scenario?.slug || '').startsWith('academy-datacenter-')
    ))
  )
  const isSocLab = !isCrossTech && (
    consolesKind === 'soc'
    || (!consolesKind && (
      scenario?.simulation_type === 'soc'
      || scenario?.technology?.slug === 'soc'
      || (scenario?.slug || '').startsWith('soc-')
      || (scenario?.slug || '').startsWith('academy-soc-')
    ))
  )
  const isAzureLab = !isCrossTech && (
    consolesKind === 'azure'
    || (!consolesKind && (
      scenario?.simulation_type === 'azure'
      || scenario?.technology?.slug === 'azure'
      || (scenario?.slug || '').startsWith('azure-')
      || (scenario?.slug || '').startsWith('academy-azure-')
    ))
  )
  const isGcpLab = !isCrossTech && (
    consolesKind === 'gcp'
    || (!consolesKind && (
      scenario?.simulation_type === 'gcp'
      || scenario?.technology?.slug === 'gcp'
      || (scenario?.slug || '').startsWith('gcp-')
      || (scenario?.slug || '').startsWith('academy-gcp-')
    ))
  )
  const isOpenStackLab = !isCrossTech && (
    consolesKind === 'openstack'
    || (!consolesKind && (
      scenario?.simulation_type === 'openstack'
      || scenario?.technology?.slug === 'openstack'
      || (scenario?.slug || '').startsWith('openstack-')
      || (scenario?.slug || '').startsWith('academy-openstack-')
    ))
  )
  const isK8sVmwareLab = isKubernetesVmwareScenario(scenario)
  const isK8sLab = isK8sVmwareLab || (!isCrossTech && !ownConsoleSlug && (
    consolesKind === 'k8s'
    || (!consolesKind && (
      scenario?.simulation_type === 'kubernetes'
      || scenario?.simulation_type === 'k8s'
      || scenario?.technology?.slug === 'kubernetes'
      || scenario?.technology?.slug === 'k8s'
      || scenario?.technology?.slug === 'openshift'
      || scenario?.technology?.slug === 'service-mesh'
      || (scenario?.slug || '').startsWith('kubernetes-')
      || (scenario?.slug || '').startsWith('k8s-')
      || (scenario?.slug || '').startsWith('openshift-')
      || (scenario?.slug || '').startsWith('academy-kubernetes-')
      || (scenario?.slug || '').startsWith('academy-k8s-')
      || (scenario?.slug || '').startsWith('academy-openshift-')
      || (scenario?.slug || '').startsWith('service-mesh-')
      || (scenario?.slug || '').startsWith('academy-service-mesh-')
      || (scenario?.slug || '').startsWith('istio-')
      || (scenario?.slug || '').startsWith('linkerd-')
    ))
  ))
  // CI/CD / GitOps / GitHub Actions — after k8s so kubernetes-* slugs under devops
  // folder do not open the wrong console.
  const isDevOpsPipelineLab = !isCrossTech && !isK8sLab && (
    consolesKind === 'cicd'
    // Grafana/Prometheus labs whose slug merely contains a CI word (graf-alert-pipeline) belong to the Monitoring console.
    || (!consolesKind && !monitoringTech && (
      ['devops', 'gitops', 'github', 'cicd', 'devsecops-supplychain'].includes(techSlugLc)
      || scenario?.simulation_type === 'devops'
      || /jenkins|gitlab|pipeline|argocd|flux|helm|sonar|ci-pipeline|cicd|gitops|github|gh-actions|academy-gitops|academy-devops|devsecops|supplychain|cosign|sbom/.test(
        (scenario?.slug || '').toLowerCase(),
      )
    ))
  )
  const isDockerLab = !isCrossTech && !isK8sLab && (
    consolesKind === 'docker'
    || (!consolesKind && (
      scenario?.simulation_type === 'docker'
      || scenario?.technology?.slug === 'docker'
      || (scenario?.slug || '').startsWith('docker-')
      || (scenario?.slug || '').startsWith('academy-docker-')
    ))
  )
  // GPU node / AI-infrastructure labs (gn-*, inf-*): graded on a modelled GPU node. Selected by YAML `consoles: [gpu]` or the lab slug
  // prefix; the legacy gpu-* and academy-gpu-* terminal labs keep the terminal.
  const isGpuLab = !isCrossTech && (
    consolesKind === 'gpu'
    || (!consolesKind && /^(gn|inf)-/.test(scenario?.slug || ''))
  )
  const isNetlabLab = !isCrossTech && (
    consolesKind === 'netlab'
    || (!consolesKind && (scenario?.slug || '').startsWith('net-') && scenario?.technology?.slug === 'networking')
  )
  // Security workbench (security + devsecops-supplychain remediation labs): code / config / pipeline editing graded by hidden attack and
  // legitimate-use cases. Selected by YAML `consoles: [secops]` or simulation_type; never by slug (legacy security labs stay terminal labs).
  const isSecopsLab = !isCrossTech && (
    consolesKind === 'secops'
    || (!consolesKind && scenario?.simulation_type === 'secops')
  )
  const isSimPrimaryLab = (!isCrossTech || isK8sVmwareLab) && (
    isSecopsLab || isAwsLab || isDevOpsPipelineLab || isTerraformSimLab || isAwxLab || isMonitoringLab || isWindowsGuiLab
    || isPeopleSoftLab || isBaremetalGuiLab || isDataDashboardLab || isAgentLab
    || isNmapLab || isWiresharkLab || isOtelLab || isMeshLab
    || isCommvaultLab || isNetappLab || isDellemcLab || isDatacenterLab || isSocLab || isAzureLab || isGcpLab
    || isOpenStackLab || isK8sLab || isDockerLab || isNetlabLab || isGpuLab
  )
  const primarySimKind = isSecopsLab ? 'secops'
    : isAwsLab ? 'aws'
    : isK8sLab ? 'k8s'
    : isDockerLab ? 'docker'
    : isGpuLab ? 'gpu'
    : isNetlabLab ? 'netlab'
    : isDevOpsPipelineLab ? 'cicd'
    : isTerraformSimLab ? 'terraform'
    : isAwxLab ? 'awx'
    : isMonitoringLab ? 'monitoring'
    : isWindowsGuiLab ? 'windows'
    : isPeopleSoftLab ? 'peoplesoft'
    : isBaremetalGuiLab ? 'baremetal'
    : isDataDashboardLab ? 'datadashboard'
    : isAgentLab ? 'agent'
    : isNmapLab ? 'nmap'
    : isWiresharkLab ? 'wireshark'
    : isOtelLab ? 'otel'
    : isMeshLab ? 'mesh'
    : isCommvaultLab ? 'commvault'
    : isNetappLab ? 'netapp'
    : isDellemcLab ? 'dellemc'
    : isDatacenterLab ? 'datacenter'
    : isSocLab ? 'soc'
    : isAzureLab ? 'azure'
    : isGcpLab ? 'gcp'
    : isOpenStackLab ? 'openstack'
    : null
  const isCrossTechMonitoring = isCrossTech && !hasTicketConsoles && (
    ['grafana', 'prometheus'].includes(scenario?.technology?.slug)
    || /monitor|grafana|prometheus/.test((scenario?.slug || '').toLowerCase())
  )
  const isCrossTechMonitoringSplit = isCrossTechMonitoring
  const crossTechMonitoringFlavor = isCrossTechMonitoring && scenario?.technology?.slug === 'prometheus'
    ? 'prometheus' : 'grafana'
  // coding_mode scenarios open a browser surface instead of a terminal. Prompt
  // Engineering lessons reuse coding_mode with coding_kind/coding_spec.kind ===
  // 'prompt' to open the PromptPlayground; everything else opens the code IDE.
  // Hero packs set coding_mode; also open IDE when coding_spec.files exist for
  // coding technologies (JS/React/Java/HTML/shell) so mis-seeded rows still work.
  // pe-* labs ship a solution file graded by running the prompt through a stub model: they open the code IDE.
  const isPromptLab = isPromptPlaygroundLab(scenario)
  const codingTechSlugs = new Set([
    'javascript', 'react', 'java', 'html', 'shell-script', 'nodejs', 'typescript', 'python',
  ])
  const hasCodingSpecFiles = Array.isArray(scenario?.coding_spec?.files)
    && scenario.coding_spec.files.length > 0
  const isCodingLab = !isPromptLab && (
    Boolean(scenario?.coding_mode)
    || (codingTechSlugs.has(techSlugLc) && hasCodingSpecFiles)
  )

  // Hosted-as comes from the Lab Server persona (terminal banner + lab_hosts).
  // When Linux is hosted on VMware/AWS/Azure/GCP, surface Open <Console> so the
  // learner can see the SAME guest in that product UI.
  const hostPlatform = (
    session?.host_platform
    || session?.lab_hosts?.[0]?.host_platform
    || ''
  ).toLowerCase()
  const hostedAsLabel = session?.hosted_as || session?.lab_hosts?.[0]?.hosted_as || ''
  const scenarioSlug = scenario?.slug || ''
  // Open VMware only with explicit vmware_link — never from host-platform
  // rotation (linux/rhel labs rotate aws|vmware|azure|gcp and were advertising
  // unpaid consoles) or loose slug matches (e.g. Commvault "vmware-discovery").
  // Revenue lock: scenario link AND an active VMware/Datacenter subscription.
  const explicitVmwareScenario = scenario?.vmware_link === true
    || consolesInclude(scenario?.consoles, 'vmware')
  const vmwareServerHref = `/vmware/${sessionId}?scenario=${scenario?.slug || ''}`
  const showSimVmwareLink = canOpenCompanionConsole(techSubs, explicitVmwareScenario, 'vmware') && (
    isAwxLab || isMonitoringLab || isWindowsGuiLab || isCommvaultLab || isNetappLab || isDellemcLab || isTerraformSimLab
  )
  // Datacenter overlay only when the scenario opts in (not host flavor alone).
  const explicitDatacenterScenario = scenario?.datacenter_link === true
    || consolesInclude(scenario?.consoles, 'datacenter')
    || consolesInclude(scenario?.consoles, 'bmc')
    || techSlugLc === 'ai-infra'
  // ai-infra unlocks DC companion (same entitlement pattern as AWX) — BM/DCOps
  // workflows live inside AI Infra Engineering, not only the Datacenter tech sub.
  const canDatacenterCompanion = techSlugLc === 'ai-infra'
    || userHasTechAccess(techSubs, 'ai-infra')
    || userHasTechAccess(techSubs, 'datacenter')
  const showDatacenterLink = !hasTicketConsoles && !isDatacenterLab && explicitDatacenterScenario && (
    techSlugLc === 'ai-infra'
      ? canDatacenterCompanion
      : canOpenCompanionConsole(techSubs, true, 'datacenter')
  )
  // Locked chips: scenario needs the companion console but learner lacks the sub.
    && !canDatacenterCompanion && !showDatacenterLink
    && techSlugLc !== 'ai-infra'
  // Academy AWS packs grade via Lab Server FIXED-OK (terminal primary), but
  // entitled learners should still open the AWS Console as a companion so
  // EC2/S3/IAM practice matches the lab copy. Also surface when the Lab Server
  // is hosted on AWS (or Azure/GCP) so "Hosted as" matches a real Open link.
  const canAwsConsole = userHasTechAccess(techSubs, 'aws')
  const canAzureConsole = userHasTechAccess(techSubs, 'azure')
  const canGcpConsole = userHasTechAccess(techSubs, 'gcp')
  // AWX is Ansible's product surface — ai-infra alone must not unlock it (revenue).
  const canAwxConsole = userHasTechAccess(techSubs, 'ansible')
    || userHasTechAccess(techSubs, 'ansible-awx')

  const showHostedAwsLink = !hasTicketConsoles && !isAwsLab && canAwsConsole && (
    isAwsAcademyLab
    || hostPlatform === 'aws'
    || techSlugLc === 'aws'
    // Terraform labs are graded on their own modelled account inside the workspace IDE; a separate AWS console would show unrelated state.
    || scenario?.aws_link === true
    || consolesInclude(scenario?.consoles, 'aws')
    || managedCloudOf(scenario) === 'aws'
  )
  // Companion MAAS/LXD only when entitled to baremetal OR to the owning lab tech
  // (ai-infra / terraform / vyos). Scenario flags alone used to open unpaid consoles.
  const canBaremetalCompanion = userHasTechAccess(techSubs, 'baremetal')
    || userHasTechAccess(techSubs, 'ai-infra')
    || techSlugLc === 'ai-infra'
    || userHasTechAccess(techSubs, 'terraform')
    || techSlugLc === 'terraform'
    || isTerraformSimLab
    || (isVyosLab && (userHasTechAccess(techSubs, 'vyos') || techSlugLc === 'vyos'))
  const showHostedBaremetalLink = !hasTicketConsoles && !isBaremetalGuiLab && canBaremetalCompanion && (
    techSlugLc === 'ai-infra'
    || isVyosLab
    || scenario?.baremetal_link === true
    || consolesInclude(scenario?.consoles, 'baremetal')
    || consolesInclude(scenario?.consoles, 'maas')
    || consolesInclude(scenario?.consoles, 'lxd')
  )
  // Prefer dedicated LXD console whenever the lab is LXD-shaped — even if MAAS
  // is also primary (AI Infra GPU passthrough / batch jobs).
  const showLxdLink = !hasTicketConsoles && (
    consolesInclude(scenario?.consoles, 'lxd')
    || /lxd|lxc/.test((scenario?.slug || '').toLowerCase())
    || scenario?.lxd_link === true
    || (
      !isBaremetalGuiLab && (
        techSlugLc === 'ai-infra'
        || techSlugLc === 'lxd'
        || techSlugLc === 'baremetal'
        || consolesInclude(scenario?.consoles, 'baremetal')
      )
    )
  )
  const showHostedAzureLink = !hasTicketConsoles && !isAzureLab && canAzureConsole && (
    hostPlatform === 'azure' || techSlugLc === 'azure' || managedCloudOf(scenario) === 'azure'
  )
  const showHostedGcpLink = !hasTicketConsoles && !isGcpLab && canGcpConsole && (
    hostPlatform === 'gcp' || techSlugLc === 'gcp' || managedCloudOf(scenario) === 'gcp'
  )
  // When a dedicated console is primary, keep a visible "Lab console" chip so
  // learners never wonder where the GUI went (VMware-parity affordance).
  const primaryConsoleLabel = {
    aws: 'AWS Console',
    azure: 'Azure Portal',
    gcp: 'GCP Console',
    openstack: 'OpenStack Horizon',
    kubernetes: 'Kubernetes Console',
    k8s: 'Kubernetes Console',
    openshift: 'Kubernetes Console',
    docker: 'Docker Host Console',
    gpu: 'GPU Node Console',
    netlab: 'Network Lab Console',
    datacenter: 'Data Center Floor',
    soc: 'SOC Console',
    secops: 'Security Workbench',
    commvault: 'CommCell Console',
    netapp: 'ONTAP System Manager',
    dellemc: 'Dell EMC Unisphere',
    cicd: (scenario?.technology?.slug || '').toLowerCase() === 'gitops'
      || /gitops|academy-gitops/.test((scenario?.slug || '').toLowerCase())
      ? 'GitOps: Argo CD / Flux'
      : /github/.test((scenario?.slug || '').toLowerCase()) ? 'GitHub Actions' : 'CI/CD Pipeline',
    terraform: 'Terraform Workspace',
    awx: 'AWX',
    monitoring: 'Monitoring',
    otel: 'OpenTelemetry',
    mesh: 'Service Mesh',
    windows: 'Windows Server',
    peoplesoft: 'PeopleSoft',
    baremetal: 'Bare Metal',
  }[primarySimKind] || null
  const showVmwareCompanionLink = !hasTicketConsoles && !isVmwareLab && canOpenCompanionConsole(techSubs, explicitVmwareScenario, 'vmware')
  // Ansible terminal labs run playbooks from the shell, so the terminal stays
  // primary (we do NOT make them AWX-primary). Surface Open AWX for Ansible tech
  // labs (and explicit AWX/controller slugs) when the learner has ansible access.
  // ai-infra (+ consoles awx) always get Open AWX even on cross_technology packs;
  // other ansible labs still hide the chip on cross-tech to avoid chrome noise.
  const showAwxLink = !hasTicketConsoles && !isAwxLab && canAwxConsole
    && (
      techSlugLc === 'ai-infra'
      || consolesInclude(scenario?.consoles, 'awx')
      || (
        !isCrossTech && (
          scenario?.awx_link === true
          || scenario?.simulation_type === 'ansible'
          || scenario?.simulation_type === 'ansible-awx'
          || techSlugLc === 'ansible'
          || /(?:^|-)(awx|tower)(?:-|$)/i.test(scenarioSlug)
        )
      )
    )
  // YAML-driven companion set (entitlements still gate the chips below).
  const yamlCompanionChips = companionChipsFromConsoles(scenario?.consoles, { techSlug: techSlugLc })
  const showVyosLink = !hasTicketConsoles && (isVyosLab || yamlCompanionChips.includes('vyos'))
  const showPackerLink = !hasTicketConsoles && (isPackerLab || yamlCompanionChips.includes('packer'))
  // Floating strip chips — always visible above fullscreen companions.
  const floatingCompanionChips = (() => {
    const ordered = []
    const add = (kind, ok) => { if (ok && !ordered.includes(kind)) ordered.push(kind) }
    add('vyos', showVyosLink)
    add('baremetal', showHostedBaremetalLink || isBaremetalGuiLab)
    add('lxd', showLxdLink)
    add('awx', showAwxLink || isAwxLab)
    add('packer', showPackerLink)
    add('datacenter', showDatacenterLink)
    add('terraform', isTerraformSimLab || yamlCompanionChips.includes('terraform'))
    add('aws', showHostedAwsLink || isAwsLab)
    add('azure', showHostedAzureLink || isAzureLab)
    add('gcp', showHostedGcpLink || isGcpLab)
    return ordered
  })()

  return {
    ticketConsoles, hasTicketConsoles, isCrossTech, isVmwareLab, isMonitoringLab, monitoringFlavor, isNmapLab,
    isWiresharkLab, isDataDashboardLab, isAgentLab, isWindowsGuiLab, isPeopleSoftLab, isAwxLab, isTerraformSimLab,
    isPackerLab, isBaremetalGuiLab, isNetappLab, isDellemcLab, isDevOpsPipelineLab, isSimPrimaryLab, primarySimKind,
    isCrossTechMonitoring, isCrossTechMonitoringSplit, crossTechMonitoringFlavor, isPromptLab, isCodingLab,
    hostedAsLabel, scenarioSlug, vmwareServerHref, showSimVmwareLink, showDatacenterLink, showHostedAwsLink,
    showHostedBaremetalLink, showLxdLink, showHostedAzureLink, showHostedGcpLink, primaryConsoleLabel,
    showVmwareCompanionLink, showAwxLink, showVyosLink, showPackerLink, floatingCompanionChips,
  }
}
