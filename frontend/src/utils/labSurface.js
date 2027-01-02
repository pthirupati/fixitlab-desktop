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

export function resolveLabSurface(scenario, { techSubs = null, session = null } = {}) {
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
   
    sessionId } = useParams()   const navigate = useNavigate()   const startTimer = useLabStore((s) => s.startTimer)   const stopTimer = useLabStore((s) => s.stopTimer)   const clearSession = useLabStore((s) => s.clearSession)   const untimed = useLabStore((s) => s.untimed)   const setUntimed = useLabStore((s) => s.setUntimed)   const [pausing,
    setPausing] = useState(false)    const [session, setSession] = useState(null)   const [loading,
    setLoading] = useState(true)   const [provisioning, setProvisioning] = useState(false)   const [provisioningStep,
    setProvisioningStep] = useState(0)   const [provisioningElapsed,
    setProvisioningElapsed] = useState(0)   const [provisioningStuck,
    setProvisioningStuck] = useState(false)   const [isCloudLab, setIsCloudLab] = useState(false)   const [validating,
    setValidating] = useState(false)   const [validationResult,
    setValidationResult] = useState(null)   const [browserHintsOpen,
    setBrowserHintsOpen] = useState(false)   const [hints, setHints] = useState({ revealed: [], tiers: [],
    next_available: false, total_hints: 0, hints_used: 0, interview_mode: false })   const [interviewMode,
    setInterviewMode] = useState(false)   const [failedValidationCount,
    setFailedValidationCount] = useState(0)   const [collapsedHints,
    setCollapsedHints] = useState({})   const { feedback: hintFeedback, mark: markHintFeedback,
    seed: seedHintFeedback } = useHintFeedback(sessionId)   // Lab panel: open on a desktop-sized window so the task is visible; choice and width are remembered.   const [sidebarOpen,
    setSidebarOpen] = usePersistentState(     'fixitlab_lab_panel_open',
    typeof window !== 'undefined' && window.innerWidth >= (IS_DESKTOP ? 768 : 1024))   const [panelWidth,
    setPanelWidth] = usePersistentState('fixitlab_lab_panel_width',
    340)   const isMobile = useIsMobile()   const [sidebarTab,
    setSidebarTab] = useState('instructions') // instructions | guided | hints | result   const [guidedStep,
    setGuidedStep] = useState(0)   const [guidedDone, setGuidedDone] = useState({})   const [showStopConfirm,
    setShowStopConfirm] = useState(false)   const [stopping,
    setStopping] = useState(false)   // Same-tab BroadcastChannel delivers lab_stopped to THIS tab too — ignore   // while we are mid-stop so we do not navigate before cloud teardown finishes.   const stoppingRef = useRef(false)   const [showShortcuts,
    setShowShortcuts] = useState(false)   const shortcutsPanelRef = useModalA11y(showShortcuts,
    () => setShowShortcuts(false))   const [terminalFullscreen,
    setTerminalFullscreen] = useState(false)   // Feature: Lab time extension   const [extending,
    setExtending] = useState(false)   const [extensionsUsed,
    setExtensionsUsed] = useState(0)   // Feature: Ask AI coaching hint   const [aiHint,
    setAiHint] = useState(null)   const [aiHintLoading,
    setAiHintLoading] = useState(false)   const [aiCreditsRemaining,
    setAiCreditsRemaining] = useState(null)   // Bookmarking existed on Scenarios / ScenarioDetail / Dashboard but not on the   // lab surface,
    which is exactly where a learner decides "I want to come back   // to this one" (audit L2339). Seeded from the scenario payload when the   // serializer carries it; the toggle response is authoritative after that.   const [bookmarked,
    setBookmarked] = useState(false)   const [bookmarking,
    setBookmarking] = useState(false)   // Whether this session actually has a terminal recording worth replaying.   // SessionReplay is only linked from LabHistory today (audit L2324),
    but it   // cannot be linked unconditionally at completion: the backend's replay   // endpoint get_or_creates an EMPTY SessionRecording for any session that   // never recorded one,
    so every GUI-simulator lab returns `events: []` and a   // blanket link would send half of all learners to an empty page. Probed once   // on completion; the link renders only on a non-empty recording.   const [replayAvailable,
    setReplayAvailable] = useState(false)   // Feature: Scenario star rating   const [hasRated,
    setHasRated] = useState(false)   const [rating, setRating] = useState(0)   const [ratingHover,
    setRatingHover] = useState(0)   const [ratingSubmitting,
    setRatingSubmitting] = useState(false)   const [jiraComments, setJiraComments] = useState([])   const [,
    setJiraActivity] = useState([])   const [jiraTicket, setJiraTicket] = useState(null)   const [jiraTransitioning,
    setJiraTransitioning] = useState(false)   const { pending: jiraPendingReply,
    startPendingPoll: startJiraReplyPoll } = useJiraTeamReplyPoll()   // ── ITSM (ServiceNow-style) ticket state ──   const [itsmTicket,
    setItsmTicket] = useState(null)   const [itsmMeta, setItsmMeta] = useState(null)   const [itsmConfig,
    setItsmConfig] = useState(null)   const [itsmBusy, setItsmBusy] = useState(false)   const [closingIn,
    setClosingIn] = useState(null)   const [terminalHost,
    setTerminalHost] = useState('primary')   const [showSimWizard,
    setShowSimWizard] = useState(false)   // Grafana/Prometheus simulator overlay (opened from the lab toolbar button).   const [showMonitoringSim,
    setShowMonitoringSim] = useState(false)   // Nmap + Wireshark simulator overlays (opened from the lab toolbar buttons).   const [showNmapSim,
    setShowNmapSim] = useState(false)   const [showWiresharkSim,
    setShowWiresharkSim] = useState(false)   // Data Science dashboard simulator overlay (opened from the lab toolbar button).   const [showDataDashboardSim,
    setShowDataDashboardSim] = useState(false)   // AI Agent / Workflow simulator overlay (opened from the lab toolbar button).   const [showAgentSim,
    setShowAgentSim] = useState(false)   // Windows Server GUI simulator overlay (opened from the lab toolbar button).   const [showWindowsSim,
    setShowWindowsSim] = useState(false)   const [showPeopleSoftSim,
    setShowPeopleSoftSim] = useState(false)   const [showAwxSim,
    setShowAwxSim] = useState(false)   const awxIsPrimaryRef = useRef(false)   const [showTerraformSim,
    setShowTerraformSim] = useState(false)   const [showAwsSim, setShowAwsSim] = useState(false)   const [showCicdSim,
    setShowCicdSim] = useState(false)   const [showAzureSim, setShowAzureSim] = useState(false)   const [showGcpSim,
    setShowGcpSim] = useState(false)   const [simTerminalOpen,
    setSimTerminalOpen] = useState(false)   const [showBaremetalSim,
    setShowBaremetalSim] = useState(false)   const [showLxdSim,
    setShowLxdSim] = useState(false)   const [showDatacenterSim,
    setShowDatacenterSim] = useState(false)   const [showPackerSim,
    setShowPackerSim] = useState(false)   const [showVyosSim,
    setShowVyosSim] = useState(false)   // The console of a cross-technology lab that is open over the terminal.   const [crossConsole,
    setCrossConsole] = useState(null)   const closeCrossConsole = useCallback(() => setCrossConsole(null),
    [])   // Bumped by the sim error-boundary "Reset saved state" action to force a   // clean remount of the primary simulator subtree after re-seeding its store.   const [simResetNonce,
    setSimResetNonce] = useState(0)   // Companion console entitlement (VMware / Datacenter) — fetched once per lab.   const [techSubs,
    setTechSubs] = useState(null)   const [mobileInput, setMobileInput] = useState('')   const [showMobileInput,
    setShowMobileInput] = useState(false)   const terminalRefs = useRef({})   const [terminalReady,
    setTerminalReady] = useState({})   const pendingSendRef = useRef({})   const sendCancelRef = useRef({})   const [sshClientTarget,
    setSshClientTarget] = useState(null)    // A LabTerminal reports readiness (backend shell_ready or the sim/cloud   // fallback timer). Record it per-host and flush any command that was queued   // while that host's terminal was still spinning up its xterm/WebSocket.   const handleTerminalReady = useCallback((hostKey) => {     setTerminalReady((prev) => (prev[hostKey] ? prev : { ...prev,
    [hostKey]: true }))     const pending = pendingSendRef.current[hostKey]     if (pending) {       // Stop the polling loop first so it can't also fire a (spurious) error.       sendCancelRef.current[hostKey]?.()       delete sendCancelRef.current[hostKey]       delete pendingSendRef.current[hostKey]       const term = terminalRefs.current[hostKey]       if (term?.sendCommand?.(pending)) {         toast.success(`Sent: ${pending.split('\n')[0].slice(0,
    42)}`, { duration: 2000 })       }     }   },
    [])    const TOAST = {}    const labChannelRef = useRef(null)  // BroadcastChannel for cross-tab sync   const idleResetRef = useRef(null)   const closeTimerRef = useRef(null)   const closeCountdownRef = useRef(null)   // Always-fresh technology slug so cross-tab / async handlers can route back to   // the right technology page without re-subscribing on every session change.   // Seed it from the launch-time slug (passed via router state by the launcher)   // so completion redirects work even for sessions whose detail payload never   // populated technology (simulation / coding / cross-tech labs).   const techSlugRef = useRef(useLocation().state?.techSlug || '')   const scenarioSlugRef = useRef(useLocation().state?.scenarioSlug || '')    const LAB_CLOSE_SECONDS = 10    const cleanupLabResources = useCallback(() => {     if (sessionId) {       closeLabChildTabs(sessionId)       purgeGuestStateForLab(sessionId)     }     clearSession()     stopTimer()   },
    [clearSession, stopTimer, sessionId])    const scheduleLabClose = useCallback((result,
    slug) => {     if (closeTimerRef.current) clearTimeout(closeTimerRef.current)     if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)      setClosingIn(LAB_CLOSE_SECONDS)     toast(`Lab is closing in ${LAB_CLOSE_SECONDS} seconds…`,
    { icon: '⏳', duration: LAB_CLOSE_SECONDS * 1000,
    ...TOAST })      closeCountdownRef.current = setInterval(() => {       setClosingIn(prev => (prev != null && prev > 1 ? prev - 1 : prev))     },
    1000)      closeTimerRef.current = setTimeout(() => {       if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)       setClosingIn(null)       cleanupLabResources()       const sc = session?.scenario || session?.scenario_detail || {}       const dest = getLabExitPath(session,
    slug || sc.slug, techSlugRef, scenarioSlugRef)       navigate(dest,
    {         state: {           labCompleted: true, score: result?.score, scenarioTitle: sc.title, }, })     },
    LAB_CLOSE_SECONDS * 1000)   }, [LAB_CLOSE_SECONDS, cleanupLabResources, navigate,
    session])    useEffect(() => () => {     if (closeTimerRef.current) clearTimeout(closeTimerRef.current)     if (closeCountdownRef.current) clearInterval(closeCountdownRef.current)   },
    [])    useEffect(() => {     setGuidedStep(0)     setGuidedDone({})     setReplayAvailable(false)   },
    [sessionId])    // Seed the bookmark pip from whatever the session payload carries. The lab   // session serializer does not always include is_bookmarked,
    so absent means   // "show unbookmarked" — toggling still writes the correct server-side state   // because the endpoint is a get_or_create/delete toggle keyed on (user,
    scenario).   useEffect(() => {     const sc = session?.scenario_detail || session?.scenario     if (sc && typeof sc.is_bookmarked === 'boolean') setBookmarked(sc.is_bookmarked)   },
    [session])    // Probe the recording once the lab is graded,
    so the result panel can offer a   // replay link ONLY when there is something to replay. Failure is silent and   // simply hides the link — an unreachable review tool is a far better outcome   // than a link to an empty player (audit L2324).   useEffect(() => {     if (!validationResult || !sessionId) return     let active = true     labApi.getSessionReplay(sessionId)       .then((data) => {         if (active) setReplayAvailable((data?.events?.length || 0) > 0)       })       .catch(() => { if (active) setReplayAvailable(false) })     return () => { active = false }   },
    [validationResult,
    sessionId])    // Terraform IDE / Packer / companions → open overlay in this lab (mutual exclusion).   useEffect(() => {     const onOpen = (ev) => {       const kind = ev?.detail?.kind       if (!kind) return       // Close every companion first so AWX/VyOS/MAAS never stack or hide each other.       setShowBaremetalSim(false)       setShowLxdSim(false)       setShowAwsSim(false)       setShowAzureSim(false)       setShowGcpSim(false)       setShowDatacenterSim(false)       setShowAwxSim(false)       setShowPackerSim(false)       setShowVyosSim(false)       setShowTerraformSim(false)       if (kind === 'baremetal' || kind === 'maas') setShowBaremetalSim(true)       else if (kind === 'lxd') setShowLxdSim(true)       else if (kind === 'aws') setShowAwsSim(true)       else if (kind === 'azure') setShowAzureSim(true)       else if (kind === 'gcp') setShowGcpSim(true)       else if (kind === 'datacenter') setShowDatacenterSim(true)       else if (kind === 'awx') setShowAwxSim(true)       else if (kind === 'packer') setShowPackerSim(true)       else if (kind === 'vyos') setShowVyosSim(true)       else if (kind === 'terraform') setShowTerraformSim(true)     }     window.addEventListener('fixitlab:open-companion',
    onOpen)     return () => window.removeEventListener('fixitlab:open-companion', onOpen)   },
    [])    // Companion console entitlement (VMware / Datacenter) — revenue lock.   useEffect(() => {     let cancelled = false     subscriptionApi.getMySubscriptions()       .then((data) => {         if (!cancelled) setTechSubs(data || { subscriptions: [],
    complimentary_access: false })       })       .catch(() => {         if (!cancelled) setTechSubs({ subscriptions: [],
    complimentary_access: false })       })     return () => { cancelled = true }   },
    [sessionId])    // Keyboard shortcuts   const toggleHints = useCallback(() => {     setSidebarTab('hints')     setSidebarOpen(prev => {       if (sidebarTab === 'hints') return !prev       return true     })   },
    [sidebarTab])    useLabShortcuts({     onValidate: () => { if (!validating && !validationResult?.passed) handleValidate() },
    onToggleHints: toggleHints, onToggleSidebar: () => setSidebarOpen(p => !p), disabled: loading,
    })    // Single-key shortcuts: V, H, F, R,
    ?   useEffect(() => {     if (loading) return     const handleKey = (e) => {       // Skip when focus is on a text input or textarea       const tag = document.activeElement?.tagName?.toLowerCase()       if (tag === 'input' || tag === 'textarea' || document.activeElement?.isContentEditable) return       switch (e.key) {         case 'v':         case 'V':           if (!validating && !validationResult?.passed) handleValidate()           break         case 'h':         case 'H':           toggleHints()           break         case 'f':         case 'F':           setTerminalFullscreen(p => {             const next = !p             setSidebarOpen(next ? false : true)             return next           })           break         case 'r':         case 'R':           // Reset timer display: restart the visible countdown from current remaining           // (We call startTimer with the current value to re-render the badge)           break         case '?':           setShowShortcuts(p => !p)           break         default:           break       }     }     window.addEventListener('keydown',
    handleKey)     return () => window.removeEventListener('keydown', handleKey)   }, [loading, validating,
    validationResult,
    toggleHints])    // ── Cross-tab sync: detect when lab is stopped/expired from another tab ──   useEffect(() => {     if (typeof BroadcastChannel === 'undefined') return      const channel = new BroadcastChannel(`fixitlab_lab_sync_${sessionId || 'global'}`)     labChannelRef.current = channel      channel.onmessage = (event) => {       const { type,
    sessionId: stoppedId, reason,
    closingDelayMs } = event.data || {}       if (type === 'lab_activity' && stoppedId === sessionId) {         idleResetRef.current?.()         return       }       if (type === 'lab_stopped' && stoppedId === sessionId) {         // User-initiated stop on this tab owns navigation after teardown.         if (stoppingRef.current) return         const finish = () => {           cleanupLabResources()           const msg = reason === 'completed' ? 'Lab completed in another tab!'             : reason === 'expired' ? 'Lab time expired!'             : 'Lab was stopped in another tab'           toast(msg,
    { icon: '🔄', duration: 4000, ...TOAST })           navigate(getLabExitPath(null, '', techSlugRef,
    scenarioSlugRef))         }         if (reason === 'completed' && closingDelayMs > 0) {           toast(`Lab completed — closing in ${Math.ceil(closingDelayMs / 1000)}s…`,
    { icon: '✅', duration: closingDelayMs, ...TOAST })           setTimeout(finish,
    closingDelayMs)           return         }         finish()       }     }      return () => {       channel.close()       labChannelRef.current = null     }   },
    [sessionId, cleanupLabResources,
    navigate])    // ── Background status poll (every 30s) — detect server-side termination ──   useEffect(() => {     if (!session) return     let cancelled = false      const pollInterval = setInterval(async () => {       if (cancelled || stoppingRef.current) return       try {         const lab = await labApi.getSessionStatus(sessionId)         if (cancelled || stoppingRef.current) return         if (lab.status === 'TERMINATED' || lab.status === 'EXPIRED' || lab.status === 'FAILED' || lab.status === 'COMPLETED') {           cleanupLabResources()           const msg = lab.status === 'COMPLETED' ? 'Lab completed!'             : lab.status === 'EXPIRED' ? 'Lab time expired!'             : 'Lab session ended'           toast(msg,
    { icon: lab.status === 'COMPLETED' ? '✅' : '⏰', duration: 4000, ...TOAST })           navigate(getLabExitPath(lab,
    lab.scenario?.slug, techSlugRef, scenarioSlugRef),
    {             state: lab.status === 'COMPLETED'               ? { labCompleted: true,
    scenarioTitle: lab.scenario?.title }               : undefined,
    })         }       } catch {         // Ignore polling errors — don't disrupt the user       }     },
    30000) // every 30 seconds      return () => {       cancelled = true       clearInterval(pollInterval)     }   },
    [session,
    sessionId])    // Load session info — poll if still provisioning   useEffect(() => {     let pollTimer = null     let cancelled = false     let elapsedCounter = 0     let networkErrors = 0      const loadSession = async () => {       try {         // Use lightweight single-session endpoint instead of fetching all sessions         let lab = await labApi.getSessionStatus(sessionId)         if (cancelled) return         networkErrors = 0          // Opening a paused lab resumes it.         if (lab?.paused) {           try {             await labApi.resumeLab(sessionId)           } catch (err) {             toast.error(err?.response?.data?.error || 'The lab could not be resumed.',
    { duration: 10000, ...TOAST })             navigate(getLabExitPath(lab, lab.scenario?.slug, techSlugRef,
    scenarioSlugRef))             return           }           lab = { ...lab,
    paused: false }           if (cancelled) return         }          if (!lab) {           toast.error('Lab session not found')           navigate(getLabExitPath(null,
    '', techSlugRef,
    scenarioSlugRef))           return         }          if (lab.status === 'PROVISIONING') {           setProvisioning(true)           // Desktop labs always run locally,
    whatever provider the scenario names.           const cloud = !IS_DESKTOP && (lab.provider === 'aws_ec2' || lab.provider === 'digitalocean')           setIsCloudLab(cloud)           elapsedCounter += 3           setProvisioningElapsed(elapsedCounter)           const timeoutSec = cloud ? 300 : 120           if (elapsedCounter >= timeoutSec) {             setProvisioningStuck(true)           }           // For cloud labs,
    advance steps more slowly (they take 60-90s)           if (cloud) {             setProvisioningStep(prev => {               if (prev === 0) return 1               if (prev === 1 && elapsedCounter > 15) return 2               if (prev === 2 && elapsedCounter > 40) return 3               if (prev === 3 && elapsedCounter > 70) return 4               return prev             })           } else {             setProvisioningStep(prev => Math.min(prev + 1,
    3))           }           pollTimer = setTimeout(loadSession,
    3000) // poll every 3s         } else if (lab.status === 'RUNNING') {           setProvisioning(false)           // Build session object compatible with the rest of the component           // The status endpoint returns scenario as nested object           const sessionData = {             id: lab.id,
    status: lab.status, provider: lab.provider, ssh_host: lab.ssh_host, instance_id: lab.instance_id,
    container_id: lab.container_id, time_remaining: lab.time_remaining, duration_limit: lab.duration_limit,
    started_at: lab.started_at, score: lab.score, hints_used: lab.hints_used,
    validation_passed: lab.validation_passed, scenario: lab.scenario, scenario_detail: lab.scenario,
    jira_issue_key: lab.jira_issue_key || '', jira_issue_url: lab.jira_issue_url || '',
    lab_hosts: lab.lab_hosts || [], host_platform: lab.host_platform || lab.lab_hosts?.[0]?.host_platform || '',
    hosted_as: lab.hosted_as || lab.lab_hosts?.[0]?.hosted_as || '',
    }           setSession(sessionData)            // Redirect pure VMware labs to the dedicated vSphere simulator           // UI. Cross-technology labs are NOT redirected — they open the Linux           // terminal and merely surface an "Open VMware" link (handled below),
    since           // the fix happens in the terminal after the VMware-side hardware change.           const isCrossTech = Boolean(lab.scenario?.cross_technology) || crossTechConsoles(lab.scenario).length > 0             || isTerminalOnlyLab(lab.scenario)           if (!isCrossTech && (lab.scenario?.simulation_type === 'vmware' || lab.scenario?.technology?.slug === 'vmware')) {             // replace:false so browser Back can leave the fullscreen login gate             // (audit §H1 — replace:true stranded learners who could not guess SSO).             navigate(`/vmware-sim?session=${sessionId}&scenario=${lab.scenario?.slug || ''}`,
    { replace: false })             return           }            if (lab.jira_issue_key && lab.scenario?.id) {             import('../api/jira').then(({ jiraApi }) =>               jiraApi.getScenarioTicket(lab.scenario.id,
    { details: 1 })                 .then(res => {                   setJiraComments(res.data?.recent_comments || [])                   setJiraActivity(res.data?.activity || [])                   if (res.data?.ticket) setJiraTicket(res.data.ticket)                 })                 .catch(() => { setJiraComments([]); setJiraActivity([]); setJiraTicket(null) })             )           }            // ── ITSM (ServiceNow-style) ticket — open it on first load so the           // panel has a parent ticket to raise sub-tickets from. Bound to this           // session so a Storage sub-ticket's disk hot-add hits the right sim.           if (lab.scenario?.itsm_enabled && lab.scenario?.id) {             itsmApi.getMeta().then(r => setItsmMeta(r.data)).catch(() => {})             itsmApi.ensureScenarioTicket(lab.scenario.id,
    sessionId)               .then(res => { setItsmTicket(res.data?.ticket || null); setItsmConfig(res.data?.config || null) })               .catch(() => {                 // Subscription-gated or disabled — leave the panel empty.                 setItsmTicket(null)               })           }            setUntimed(Boolean(lab.untimed))           if (lab.time_remaining > 0 && !lab.untimed) {             const expireForSession = sessionId             startTimer(lab.time_remaining,
    async () => {               // Guard: never stop/redirect if the user already moved to another lab.               const liveId = useLabStore.getState().timerSessionId               if (liveId && liveId !== expireForSession) return                toast('Lab time completed! The environment is being terminated.',
    { icon: '⏰', duration: 6000,
    ...TOAST })                try {                 await labApi.stopLab(expireForSession)               } catch (e) {                 console.warn('Failed to stop expired lab:',
    e)               }                clearSession()               stopTimer()                // Broadcast to other tabs that this lab expired               broadcastLabStopped(expireForSession,
    'expired')               closeLabChildTabs(expireForSession)               if (labChannelRef.current) {                 labChannelRef.current.postMessage({ type: 'lab_stopped',
    sessionId: expireForSession,
    reason: 'expired' })               }                // Redirect to scenarios page after brief delay               setTimeout(() => {                 navigate(getLabExitPath(lab,
    lab.scenario?.slug, techSlugRef, scenarioSlugRef), {                   state: { labExpired: true,
    scenarioTitle: lab.scenario?.title }                 })               }, 2000)             },
    expireForSession)           }           setLoading(false)         } else if (lab.status === 'FAILED') {           setProvisioning(false)           setLoading(false)           const msg = lab.error_message || lab.provision_error || 'Server failed to launch. Please try again.'           toast.error(msg)           navigate(`/scenarios/${lab.scenario?.slug || ''}`)         } else {           // TERMINATED,
    etc.           toast.error(`Lab session ended (${lab.status.toLowerCase()})`)           navigate(getLabExitPath(lab,
    lab.scenario?.slug, techSlugRef,
    scenarioSlugRef))         }       } catch (err) {         if (!cancelled) {           console.error(err)           // If session not found (404),
    redirect           if (err.response?.status === 404) {             toast.error('Lab session not found')             navigate(getLabExitPath(null,
    '', techSlugRef,
    scenarioSlugRef))             return           }           networkErrors += 1           if (networkErrors >= 3) {             toast.error('Connection issue — retrying lab status…',
    { id: 'lab-provision-net' })           }           pollTimer = setTimeout(loadSession,
    5000)         }       }     }      loadSession()     labApi.getHints(sessionId).then((data) => {       setHints(data)       setInterviewMode(!!data.interview_mode)       seedHintFeedback(data.tiers)     }).catch(console.error)      return () => {       cancelled = true       if (pollTimer) clearTimeout(pollTimer)       stopTimer()     }   },
    [sessionId])     // Auto-terminate lab on tab close / navigate away   useEffect(() => {     // Not in the desktop app: Electron cancels the close without asking,
    so the window and Quit     // would silently do nothing while a lab is running. The local lab survives a restart anyway.     if (!session || IS_DESKTOP) return      const handleBeforeUnload = (e) => {       // Only show a warning dialog — do NOT send stopLab here.       // beforeunload fires on BOTH reload and tab close,
    and we       // don't want to kill the EC2 instance on a simple page refresh.       // The lab stays alive and user can reconnect after reload.       // Actual cleanup happens via:       //   - Explicit "Stop Lab" button       //   - 30-minute idle timeout (below)       //   - Celery cleanup task (stuck PROVISIONING > 10 min,
    expired labs)       e.preventDefault()       e.returnValue = 'Your lab session is running. Are you sure you want to leave?'     }      window.addEventListener('beforeunload',
    handleBeforeUnload)     return () => window.removeEventListener('beforeunload', handleBeforeUnload)   }, [session,
    sessionId])    // Idle timeout: auto-terminate after 30 minutes of no terminal input   useEffect(() => {     // Not on the learner's own computer: a break or a read of the docs must not end the lab.     if (!session || IS_DESKTOP) return      const IDLE_TIMEOUT = 30 * 60 * 1000 // 30 minutes     let idleTimer = null      const resetIdleTimer = () => {       if (idleTimer) clearTimeout(idleTimer)       idleTimer = setTimeout(async () => {         toast('Lab terminated due to 30 minutes of inactivity.',
    { icon: '⏰', duration: 8000,
    ...TOAST })         try {           await labApi.stopLab(sessionId)         } catch (err) {           // Keep tearing down locally either way — the server-side idle reaper           // will collect the session. But log it: a stopLab that always fails           // here means sessions are leaking,
    and swallowing it hid that.           console.warn('[fixitlab] idle stopLab failed; continuing teardown:',
    err)         }         clearSession()         stopTimer()         broadcastLabStopped(sessionId,
    'idle')         closeLabChildTabs(sessionId)         navigate(getLabExitPath(session, '', techSlugRef,
    scenarioSlugRef))       },
    IDLE_TIMEOUT)     }     idleResetRef.current = resetIdleTimer      // Reset timer on any user interaction     const events = ['keydown',
    'mousedown', 'mousemove', 'touchstart', 'scroll']     events.forEach(e => window.addEventListener(e,
    resetIdleTimer,
    { passive: true }))     resetIdleTimer() // Start the timer      return () => {       if (idleTimer) clearTimeout(idleTimer)       idleResetRef.current = null       events.forEach(e => window.removeEventListener(e,
    resetIdleTimer))     }   }, [session,
    sessionId])    const handleJiraTransition = async (status) => {     if (!session?.jira_issue_key) return     setJiraTransitioning(true)     try {       const { jiraApi } = await import('../api/jira')       const res = await jiraApi.transitionIssue(session.jira_issue_key,
    status)       setJiraTicket(res.data)       setJiraComments(res.data?.comments || [])       setJiraActivity(res.data?.activity || [])       toast.success(`Ticket moved to ${status}`)       if (res.data?.is_closed && validationResult?.passed) {         toast.success('Scenario marked complete — Jira ticket closed!',
    { duration: 6000 })       }     } catch (err) {       toast.error(err.response?.data?.error || 'Failed to update ticket')     } finally {       setJiraTransitioning(false)     }   }    const handleJiraComment = async (text) => {     if (!session?.jira_issue_key) return     try {       const { jiraApi } = await import('../api/jira')       const baseline = (jiraComments || []).length       const res = await jiraApi.addComment(session.jira_issue_key,
    text)       const data = res.data || res       setJiraTicket(data)       setJiraComments(data?.comments || data?.recent_comments || [])       setJiraActivity(data?.activity || [])        if (data?.team_reply?.scheduled) {         toast.success(           `Teams notified — reply expected in ~${data.team_reply.delay_seconds || 30}s`,
    { duration: 5000 }, )         const scenarioId = session?.scenario?.id         startJiraReplyPoll(data.team_reply,
    {           commentCount: baseline + 1,
    reload: async () => {             if (!scenarioId) return baseline + 1             const fresh = await jiraApi.getScenarioTicket(scenarioId,
    { details: 1 })             const fd = fresh.data || fresh             const next = fd?.recent_comments || fd?.comments || []             setJiraComments(next)             if (fd?.ticket) setJiraTicket(fd.ticket)             setJiraActivity(fd?.activity || [])             return next.length           },
    })       } else {         toast.success('Comment posted')       }     } catch (err) {       toast.error(err.response?.data?.error || 'Failed to post comment')     }   }    // ── ITSM ticket handlers ──   const handleItsmTransition = async (state,
    extra = {}) => {     if (!itsmTicket?.id) return     setItsmBusy(true)     try {       const res = await itsmApi.transition(itsmTicket.id,
    state,
    extra)       setItsmTicket(res.data)       if (state === 'resolved' || state === 'closed') {         toast.success(`Ticket ${res.data?.number} ${res.data?.state_label?.toLowerCase()}`)       }     } catch (err) {       toast.error(err.response?.data?.error || 'Could not change ticket state')     } finally {       setItsmBusy(false)     }   }    const handleItsmTransfer = async (team,
    reason) => {     if (!itsmTicket?.id) return     setItsmBusy(true)     try {       const res = await itsmApi.transfer(itsmTicket.id,
    team,
    reason)       setItsmTicket(res.data)       toast.success(`Transferred to ${res.data?.assignment_group_label}`)     } catch (err) {       toast.error(err.response?.data?.error || 'Transfer failed')     } finally {       setItsmBusy(false)     }   }    const handleItsmRaiseSubTicket = async (payload) => {     if (!itsmTicket?.id) return     setItsmBusy(true)     try {       const res = await itsmApi.raiseSubTicket(itsmTicket.id,
    payload)       // The response carries the refreshed parent (with the new sub-ticket + notes).       if (res.data?.parent) setItsmTicket(res.data.parent)       const dev = res.data?.sub_ticket?.action_result?.device       if (dev) {         toast.success(`Storage attached ${dev}. Run a SCSI rescan (or reboot) on the server to see it.`,
    { duration: 7000 })       } else {         toast.success(`Sub-ticket ${res.data?.sub_ticket?.number} raised to the team`)       }     } catch (err) {       toast.error(err.response?.data?.error || 'Could not raise sub-ticket')     } finally {       setItsmBusy(false)     }   }    const handleValidate = async () => {     if (isPracticeLab) {       toast(PRACTICE_NOTE,
    { icon: '📝', duration: 5000,
    ...TOAST })       return     }     setValidating(true)     try {       const result = await labApi.validateLab(sessionId)       setValidationResult(result)       setSidebarTab('result')       setSidebarOpen(true)       if (result.passed) {         setFailedValidationCount(0)         toast.success(result.message || `Challenge solved! Score: ${result.score}`,
    { duration: 6000 })         stopTimer()         broadcastLabStopped(sessionId, 'completed',
    { closingDelayMs: LAB_CLOSE_SECONDS * 1000 })         if (labChannelRef.current) {           labChannelRef.current.postMessage({             type: 'lab_stopped',
    sessionId, reason: 'completed', closingDelayMs: LAB_CLOSE_SECONDS * 1000,
    })         }         const slug = session?.scenario?.slug || session?.scenario_detail?.slug || ''         scheduleLabClose(result,
    slug)         if (session?.scenario?.id) {           import('../api/jira').then(({ jiraApi }) =>             jiraApi.getScenarioTicket(session.scenario.id,
    { details: 1 })               .then(res => {                 setJiraComments(res.data?.recent_comments || [])                 setJiraActivity(res.data?.activity || [])                 if (res.data?.ticket) setJiraTicket(res.data.ticket)               })               .catch(() => {})           )         }       } else {         const nextFailures = failedValidationCount + 1         setFailedValidationCount(nextFailures)         toast('Validation failed. Keep trying!',
    { icon: '🔍',
    ...TOAST })         if (           nextFailures >= 3 &&           !interviewMode &&           !hints.interview_mode &&           (hints.hints_used || 0) === 0 &&           hints.next_available         ) {           setSidebarTab('hints')           setSidebarOpen(true)           toast('Looks like you are stuck — opening Hint 1: where to start looking.',
    {             icon: '💡', duration: 5000, ...TOAST,
    })           handleRevealHint()         }       }     } catch (err) {       toast.error(err.response?.data?.error || 'Validation error')     } finally { setValidating(false) }   }    const handleGuidedStepVerify = async (idx,
    total) => {     if (idx >= total - 1) {       handleValidate()       return     }     setValidating(true)     try {       const result = await labApi.validateGuidedStep(sessionId,
    idx)       if (result.passed) {         setGuidedDone(prev => ({ ...prev,
    [idx]: true }))         setGuidedStep(s => Math.min(total - 1,
    s + 1))         toast.success(result.message || 'Step verified — moving to the next step',
    { duration: 1800 })       } else {         // The backend now names the failing step and what it is still looking         // for (audit L2335). `output` is what the check actually saw and was         // being dropped on the floor here — show it under the explanation,
    but         // visually separate and clipped so a chatty validator cannot bury the         // guidance it is supposed to support.         const detail = String(result.output || '').trim()         const why = result.message || result.error           || 'Step not verified yet — complete the command in the terminal'         toast.error(           detail ? `${why}\n\n${detail.slice(0,
    300)}` : why, { duration: detail ? 6000 : 3500, style: { whiteSpace: 'pre-wrap' } },
    )       }     } catch (err) {       toast.error(err.response?.data?.message || err.response?.data?.error || 'Step verification failed')     } finally {       setValidating(false)     }   }    async function handleRevealHint() {     try {       const result = interviewMode || hints.interview_mode         ? await labApi.revealAiHint(sessionId)         : await labApi.revealHint(sessionId)       setHints(prev => ({         ...prev,
    revealed: result.tiers ? result.tiers.filter((t) => t.revealed) : [...prev.revealed, result.hint],
    tiers: result.tiers ?? prev.tiers, hints_used: result.hints_used,
    next_available: result.next_available ?? (result.hints_used < (result.total_hints ?? prev.total_hints)),
    total_hints: result.total_hints ?? prev.total_hints,
    }))     } catch (err) {       const code = err.response?.data?.code       if (code === 'INTERVIEW_MODE') {         setInterviewMode(true)         toast('Use AI coaching hints in interview mode',
    { icon: '🎯',
    ...TOAST })       } else {         toast.error(err.response?.data?.error || 'No more hints')       }     }   }    const toggleHintCollapsed = (order) => {     setCollapsedHints(prev => ({ ...prev,
    [order]: !prev[order] }))   }     const handlePauseLab = async () => {     if (pausing) return     setPausing(true)     try {       await labApi.pauseLab(sessionId)       toast.success('Lab paused. Resume it from Lab History or the lab\'s page.',
    TOAST)       stopTimer()       navigate('/history')     } catch (err) {       toast.error(err?.response?.data?.error || 'The lab could not be paused.',
    TOAST)     } finally {       setPausing(false)     }   }    const pauseButton = untimed && (     <button       type="button"       onClick={handlePauseLab}       disabled={pausing}       title="Set this lab aside and come back to it later"       className="flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-surface-700 text-surface-300 hover:text-white text-xs disabled:opacity-50"     >       <Pause size={13} /> {pausing ? 'Pausing…' : 'Pause'}     </button>   )    const handleExtendLab = async () => {     if (extending) return     setExtending(true)     try {       const res = await labApi.extendLab(sessionId)       setExtensionsUsed(res.extensions_used)       startTimer(res.time_remaining,
    async () => {         await labApi.stopLab(sessionId)         clearSession()         navigate(getLabExitPath(session,
    '', techSlugRef,
    scenarioSlugRef))       })       toast.success(`+30 min added. ${res.extensions_remaining} extension${res.extensions_remaining !== 1 ? 's' : ''} remaining today.`)     } catch (err) {       toast.error(err.response?.data?.error || 'Extension unavailable')     } finally {       setExtending(false)     }   }    const handleAiHint = async () => {     setAiHintLoading(true)     try {       const res = await api.post(`/labs/${sessionId}/ai-hint/`)       // The endpoint returns a hint OBJECT ({content,
    ai_generated, order,
    penalty})       // for the no-question path and a string `answer` for typed questions —       // normalize to a string so React never tries to render the raw object.       const h = res.data.hint       setAiHint(typeof h === 'string' ? h : (h?.content ?? h?.answer ?? res.data.answer ?? ''))       if (res.data.credits_remaining != null) {         setAiCreditsRemaining(res.data.credits_remaining)       }     } catch (err) {       toast.error(err.response?.data?.error || 'AI hint unavailable')     } finally {       setAiHintLoading(false)     }   }    const handleToggleBookmark = async () => {     const scenarioId = session?.scenario?.id || session?.scenario_detail?.id     if (!scenarioId || bookmarking) return     setBookmarking(true)     // Optimistic: the pip is a one-bit control and a round-trip lag on it feels     // broken. Reconciled from the response,
    reverted on failure.     const next = !bookmarked     setBookmarked(next)     try {       const res = await scenarioApi.toggleBookmark(scenarioId)       setBookmarked(res.bookmarked)       toast.success(res.bookmarked ? 'Saved to bookmarks' : 'Removed from bookmarks',
    { duration: 1800 })     } catch {       setBookmarked(!next)       toast.error('Could not update bookmark')     } finally {       setBookmarking(false)     }   }    const handleRatingSubmit = async (starValue) => {     if (ratingSubmitting || hasRated) return     setRating(starValue)     setRatingSubmitting(true)     try {       const scenarioId = session?.scenario?.id || session?.scenario_detail?.id       await ratingsApi.submitRating({ ratingType: 'scenario',
    scenario: scenarioId, score: starValue,
    review: '' })       setHasRated(true)     } catch (err) {       toast.error(err.response?.data?.error || 'Failed to submit rating')     } finally {       setRatingSubmitting(false)     }   }    const handleStop = async () => {     stoppingRef.current = true     setStopping(true)     try {       if (isTerraformLab(scenario) || /aws/.test(`${scenario?.slug || ''} ${scenario?.technology?.slug || ''}`.toLowerCase())) {         resetTerraformAwsLabState()       }       // Keep the lab UI mounted until teardown finishes — clearing session early       // races the status poll and bounced users to the scenario page mid-stop.       const result = await labApi.stopLab(sessionId)        // Close sibling tabs early,
    but do NOT broadcast lab_stopped to this tab's       // channel until teardown completes (BroadcastChannel includes the sender).       closeLabChildTabs(sessionId)        // For cloud labs,
    wait until the EC2/DO instance is fully terminated       if (result?.is_cloud && !IS_DESKTOP) {         toast('Terminating cloud server — please wait...',
    { icon: '☁️', duration: 8000,
    ...TOAST })         const maxWait = 90 // seconds — DO/EC2 destroy can exceed 30s         const start = Date.now()         while ((Date.now() - start) / 1000 < maxWait) {           await new Promise(r => setTimeout(r,
    2500))           try {             const labs = await labApi.getActiveLabs()             const lab = labs.find(l => l.id === sessionId)             if (!lab || lab.status === 'TERMINATED' || lab.status === 'EXPIRED') break             if (lab.status === 'STOPPING' || lab.status === 'TERMINATING') continue           } catch {             break           }         }       }        const stopDest = getLabExitPath(session,
    '', techSlugRef, scenarioSlugRef)       clearSession()       stopTimer()       broadcastLabStopped(sessionId,
    'stopped')       if (labChannelRef.current) {         labChannelRef.current.postMessage({ type: 'lab_stopped',
    sessionId,
    reason: 'stopped' })       }       toast.success('Lab stopped successfully')       navigate(stopDest)     } catch {       toast.error('Failed to stop lab — still on this page so you can retry')     } finally {       stoppingRef.current = false       setStopping(false)       setShowStopConfirm(false)     }   }    const scenario = session?.scenario_detail || session?.scenario || {}   const isPracticeLab = Boolean(session?.scenario?.is_practice || session?.scenario_detail?.is_practice)   // Keep the technology slug in a ref so async/cross-tab handlers (which don't   // re-subscribe on session changes) can route back to the technology page.   techSlugRef.current = scenario?.technology?.slug || techSlugRef.current   scenarioSlugRef.current = scenario?.slug || scenarioSlugRef.current   const labHosts = session?.lab_hosts || []    const blockedCmds = useMemo(     () => (Array.isArray(scenario.blocked_commands) ? scenario.blocked_commands : []),
    [scenario.blocked_commands],
    )   const terminalSession = useMemo(() => {     if (!session || session.status !== 'RUNNING') return null     return {       status: session.status,
    provider: session.provider, container_id: session.container_id, instance_id: session.instance_id,
    simulation_type: scenario?.simulation_type, technology_slug: scenario?.technology?.slug,
    technology_name: scenario?.technology?.name, scenario_slug: scenario?.slug, }   }, [     session?.status,
    session?.provider, session?.container_id, session?.instance_id, scenario?.simulation_type,
    scenario?.technology?.slug, scenario?.technology?.name, scenario?.slug,
    ])    // Shared readiness/retry helper for every terminal send in this page. Instead   // of firing once and toasting on failure,
    we (1) make sure the target host is   // the active terminal (a host switch remounts the pane,
    so we must wait for   // the fresh xterm dynamic-import + WebSocket handshake),
    (2) poll isConnected()   // on a bounded loop,
    (3) queue the command so it auto-flushes on the onReady   // callback if the socket becomes ready first,
    and (4) toast a single error   // only after the timeout expires.   const sendToHostTerminal = useCallback((cmd,
    host, { timeoutMs = 6000,
    intervalMs = 200 } = {}) => {     const targetHost = host || terminalHost     const switching = targetHost !== terminalHost     if (switching) setTerminalHost(targetHost)      // Queue so onReady can flush it the moment the socket connects,
    even if that     // happens between poll ticks or before this host's terminal has mounted.     // Cancel any in-flight loop for this host first (last write wins).     sendCancelRef.current[targetHost]?.()     pendingSendRef.current[targetHost] = cmd      const cancel = scheduleReadySend(cmd,
    {       // Skip if handleTerminalReady already flushed this queued command.       getTerminal: () => (pendingSendRef.current[targetHost] === cmd ? terminalRefs.current[targetHost] : null),
    onSuccess: () => {         delete pendingSendRef.current[targetHost]         delete sendCancelRef.current[targetHost]         toast.success(`Sent: ${cmd.split('\n')[0].slice(0,
    42)}`, { duration: 2000 })       },
    onError: () => {         delete pendingSendRef.current[targetHost]         delete sendCancelRef.current[targetHost]         toast.error('Terminal not ready — wait for connection')       },
    timeoutMs, intervalMs, // A host switch remounts the pane (cold xterm import + WS handshake),
    so       // give it a tick before the first poll; a same-host send polls immediately.       initialDelayMs: switching ? intervalMs : 0,
    })     sendCancelRef.current[targetHost] = cancel   }, [terminalHost])    const sendSimCommand = useCallback((cmd,
    host) => {     sendToHostTerminal(cmd, host)   },
    [sendToHostTerminal])    // ImageDev / Packer labs: auto-open Packer IDE (must run before any early return).   // Skip when VyOS is the primary companion intent — PXE underlay labs must not   // land on Packer/MAAS by mistake.   useEffect(() => {     if (!sessionId || loading || provisioning || !scenario) return undefined     const tech = (scenario?.technology?.slug || '').toLowerCase()     const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()     const vyos = consolesInclude(scenario?.consoles,
    'vyos')       || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)     if (vyos) return undefined     const packer = consolesInclude(scenario?.consoles,
    'packer')       || (tech === 'ai-infra' && /packer|image[-_]?factory|imagedev|libguestfs|cloud-init|e2e-image|gpu-image/.test(hay))       || /packer|image[-_]?factory|imagedev/.test(hay)     if (packer) {       setShowBaremetalSim(false)       setShowAwxSim(false)       setShowVyosSim(false)       setShowPackerSim(true)     }     return undefined   },
    [sessionId, loading, provisioning,
    scenario])    // VyOS underlay labs: auto-open VyOS and close MAAS/AWX/Packer so the router   // console is what the learner sees — not Bare Metal.   useEffect(() => {     if (!sessionId || loading || provisioning || !scenario) return undefined     const tech = (scenario?.technology?.slug || '').toLowerCase()     const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()     const vyos = consolesInclude(scenario?.consoles,
    'vyos')       || (tech === 'ai-infra' && /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay))       || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)     if (vyos) {       setShowBaremetalSim(false)       setShowPackerSim(false)       setShowAwxSim(false)       setShowDatacenterSim(false)       setShowVyosSim(true)     }     return undefined   },
    [sessionId, loading, provisioning,
    scenario])    // AWX companion labs (incl. AI Infra fleet): auto-open AWX when listed in   // consoles,
    unless Packer/VyOS already owns the first screen.   useEffect(() => {     if (!sessionId || loading || provisioning || !scenario) return undefined     if (crossTechConsoles(scenario).length) return undefined // CrossTechConsoles offers them     const hay = `${scenario?.slug || ''} ${scenario?.title || ''} ${scenario?.topic || ''}`.toLowerCase()     const vyos = consolesInclude(scenario?.consoles,
    'vyos') || /(?:^|[-_/])vyos(?:[-_/]|$)/.test(hay)     const packer = consolesInclude(scenario?.consoles,
    'packer')       || /packer|image[-_]?factory|imagedev/.test(hay)     if (vyos || packer) return undefined     const awx = consolesInclude(scenario?.consoles,
    'awx')       || consolesInclude(scenario?.consoles,
    'ansible')       || /(?:^|[-_/])awx(?:[-_/]|$)/.test(hay)     // A primary AWX lab already shows the console inline (PrimaryLabSim): opening the companion overlay as well stacked a second,
    // signed-out copy of the console under it.     if (awx && !awxIsPrimaryRef.current) {       setShowBaremetalSim(false)       setShowPackerSim(false)       setShowVyosSim(false)       setShowAwxSim(true)     }     return undefined   },
    [sessionId, loading, provisioning,
    scenario])    if (loading || provisioning) {     const cloudSteps = [       { label: 'Launching cloud server',
    done: provisioningStep >= 1 }, { label: 'Booting operating system', done: provisioningStep >= 2 },
    { label: 'Installing packages & tools', done: provisioningStep >= 3 }, { label: 'Setting up broken scenario',
    done: provisioningStep >= 4 }, { label: 'Starting terminal session', done: provisioningStep >= 5 },
    ]     const dockerSteps = [       { label: IS_DESKTOP ? 'Server is provisioning' : 'Creating isolated container',
    done: provisioningStep >= 1 }, { label: 'Setting up broken scenario', done: provisioningStep >= 2 },
    { label: 'Starting terminal session', done: provisioningStep >= 3 },
    ]     const steps = isCloudLab ? cloudSteps : dockerSteps      return (     <div className="flex items-center justify-center h-screen bg-surface-950">       <div         className="text-center max-w-sm"         aria-live="polite"         aria-atomic="true"         role="status"       >         <div className="relative mb-6">           <div className="w-20 h-20 border-4 border-accent-cyan/20 border-t-accent-cyan rounded-full animate-spin mx-auto" />           <div className="absolute inset-0 flex items-center justify-center">             <div className="w-10 h-10 rounded-lg bg-gradient-to-br from-accent-cyan to-brand-600 flex items-center justify-center">               <span className="text-white font-bold text-lg">F</span>             </div>           </div>         </div>         <h2 className="text-xl font-bold text-white mb-2">           {provisioning             ? (isCloudLab ? 'Launching Cloud Server' : IS_DESKTOP ? 'Server is provisioning' : 'Preparing Lab Environment')             : 'Connecting to Lab...'}         </h2>         {provisioning && isCloudLab && (           <p className="text-sm text-accent-cyan mb-4">             Please wait — cloud servers take 60–90 seconds to boot           </p>         )}         <div className="space-y-3 mt-6">           {steps.map((step,
    i) => {             const isActive = !step.done && (i === 0 || steps[i - 1]?.done)             return (             <div key={i} className={`flex items-center gap-3 px-4 py-2 rounded-lg transition-all ${               step.done ? 'bg-accent-green/10 border border-accent-green/20' : isActive ? 'bg-surface-800/80 border border-accent-cyan/30' : 'bg-surface-800/50 border border-surface-700/50'             }`}>               {step.done ? (                 <CheckCircle2 size={16} className="text-accent-green shrink-0" />               ) : isActive ? (                 <div className="w-4 h-4 border-2 border-accent-cyan border-t-transparent rounded-full animate-spin shrink-0" />               ) : (                 <div className="w-4 h-4 rounded-full border border-surface-600 shrink-0" />               )}               <span className={`text-sm ${step.done ? 'text-accent-green' : isActive ? 'text-white' : 'text-surface-500'}`}>                 {step.label}               </span>             </div>           )})}         </div>         {provisioning && (           <p className="text-xs text-surface-500 mt-6">             {provisioningStuck               ? 'Provisioning is taking longer than expected. You can wait,
    go back,
    or retry.'               : isCloudLab               ? `Elapsed: ${provisioningElapsed}s — this usually takes 60–90 seconds`               : 'This usually takes 5–15 seconds...'}           </p>         )}         {provisioningStuck && (           <div className="flex flex-wrap gap-3 justify-center mt-4">             <button type="button" onClick={() => navigate(getLabExitPath(session,
    '', techSlugRef,
    scenarioSlugRef))} className="btn-secondary text-sm px-4">               Back to labs             </button>             <button               type="button"               onClick={() => { setProvisioningStuck(false); setProvisioningElapsed(0); window.location.reload() }}               className="btn-primary text-sm px-4"             >               Retry             </button>           </div>         )}       </div>     </div>   )}    const useDualPane = Boolean(scenario.dual_terminal && labHosts.filter(h => h.name !== 'ssh_client').length >= 2)   const dualHosts = useDualPane     ? labHosts.filter(h => h.name !== 'ssh_client').slice(0,
    2)     : []   const isSimulationLab = session?.provider === 'simulation' || scenario.lab_mode === 'simulation'   // Which screen this lab opens,
    and which companion consoles it offers (utils/labSurface.js).   const { ticketConsoles, hasTicketConsoles,
    isCrossTech, isVmwareLab, isMonitoringLab, monitoringFlavor, isNmapLab, isWiresharkLab, isDataDashboardLab,
    isAgentLab, isWindowsGuiLab, isPeopleSoftLab, isAwxLab, isTerraformSimLab, isPackerLab, isBaremetalGuiLab,
    isNetappLab, isDellemcLab, isDevOpsPipelineLab, isSimPrimaryLab, primarySimKind, isCrossTechMonitoring,
    isCrossTechMonitoringSplit, crossTechMonitoringFlavor, isPromptLab, isCodingLab, hostedAsLabel, scenarioSlug,
    vmwareServerHref, showSimVmwareLink, showDatacenterLink, showHostedAwsLink, showHostedBaremetalLink, showLxdLink,
    showHostedAzureLink, showHostedGcpLink, primaryConsoleLabel, showVmwareCompanionLink, showAwxLink, showVyosLink,
    showPackerLink, floatingCompanionChips,
  }
}
