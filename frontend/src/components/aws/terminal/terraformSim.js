// Terraform simulation for the AWS EC2 SSH / CloudShell terminal.
//
// Parses a practical subset of HCL from the working directory's *.tf files and
// applies it against the same AWS store the console renders from, so a
// `terraform apply` actually creates EC2 instances / S3 buckets / security
// groups that show up in the EC2 and S3 pages. This wires Terraform into the
// "complete stack": write HCL → apply → see it in the AWS Console → SSH in.
//
// Supported: terraform version|init|validate|fmt|plan|apply|destroy|
//            state list|show|output. Resources: aws_instance, aws_s3_bucket,
//            aws_security_group, aws_key_pair, aws_vpc, aws_subnet,
//            aws_internet_gateway, aws_route_table, aws_route,
//            aws_route_table_association, aws_eip, aws_nat_gateway
//            (others are planned but no-op).

import { parseHcl, parseBody } from './hclParser'
import { useAwsStore } from '../store/awsStore'

const TF_VERSION = 'Terraform v1.7.5\non linux_amd64\n+ provider registry.terraform.io/hashicorp/aws v5.40.0'

const TF_FILES = ['main.tf', 'variables.tf', 'outputs.tf', 'providers.tf', 'terraform.tf', 'ec2.tf', 's3.tf', 'network.tf']

function addr(r) {
  return `${r.type}.${r.name}`
}

/** Resolve `${aws_vpc.main.id}` / `aws_vpc.main.id` against the session apply ledger. */
function resolveRef(val, applied) {
  if (val == null || typeof val !== 'string') return val
  const m = val.match(/\$\{?(aws_[\w]+)\.([\w]+)\.id\}?/) || val.match(/^(aws_[\w]+)\.([\w]+)\.id$/)
  if (!m) return val
  const rec = applied.get(`${m[1]}.${m[2]}`)
  return rec?.ids?.[0] || val
}

export function createTerraform({ store, readFile, getCwd, region }) {
  // Per-session apply ledger so `destroy` can roll back what we created.
  const applied = new Map() // address -> { kind, ids: [] }

  const readConfig = () => {
    const cwd = (getCwd ? getCwd() : '/root') || '/root'
    let src = ''
    for (const f of TF_FILES) {
      const c = readFile ? readFile(`${cwd}/${f}`) : null
      if (c) src += `\n${c}\n`
    }
    return src
  }

  const planFromConfig = () => {
    const src = readConfig()
    if (!src.trim()) return { resources: [], provider: null, outputs: [], empty: true }
    return { ...parseHcl(src), empty: false }
  }

  const fmtAddr = (r) => `aws_${r.type.replace(/^aws_/, '')}.${r.name}`

  const applyResource = (r) => {
    const a = addr(r)
    if (applied.has(a)) return [] // already created this session
    const refused = (res) => [`\x1b[31mError:\x1b[0m ${a}: ${res?.error?.str || res?.error || 'the request was refused'}`]
    const region2 = (planFromConfig().provider?.region) || region || store.region
    if (r.type === 'aws_instance') {
      const count = Number(r.attrs.count) || 1
      const name = (r.attrs.tags && r.attrs.tags.Name) || r.name
      const created = store.launchInstances({
        name,
        amiId: r.attrs.ami || undefined,
        type: r.attrs.instance_type || 't3.micro',
        count,
        keyName: r.attrs.key_name || '',
        subnetId: resolveRef(r.attrs.subnet_id, applied) || '',
        securityGroups: Array.isArray(r.attrs.vpc_security_group_ids) ? r.attrs.vpc_security_group_ids.map((g) => resolveRef(g, applied)) : [],
        volumeSize: r.attrs.root_block_device?.volume_size || 8,
        volumeType: r.attrs.root_block_device?.volume_type || 'gp3',
        monitoring: !!r.attrs.monitoring,
        tags: r.attrs.tags || {},
      }) || []
      if (!created.length) return refused({ error: 'no instance was launched (check the AMI and instance type)' })
      applied.set(a, { kind: 'instance', ids: created.map((c) => c.id) })
      return created.map((c) => `${fmtAddr(r)}: Creation complete after 4s [id=${c.id}]`)
    }
    if (r.type === 'aws_s3_bucket') {
      const bname = r.attrs.bucket || r.name
      const made = store.createBucket({ name: bname, region: region2, blockPublic: true })
      if (made?.ok === false) return refused(made)
      applied.set(a, { kind: 'bucket', ids: [bname] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${bname}]`]
    }
    if (r.type === 'aws_security_group') {
      const inbound = (r.blocks || []).filter((b) => b.key === 'ingress').map((b) => {
        const ia = parseBody(b.body).attrs
        return {
          id: `sgr-${Math.random().toString(16).slice(2, 8)}`,
          type: 'Custom',
          protocol: ia.protocol || 'tcp',
          from: Number(ia.from_port) || 0,
          to: Number(ia.to_port) || 0,
          source: (Array.isArray(ia.cidr_blocks) ? ia.cidr_blocks[0] : ia.cidr_blocks) || '0.0.0.0/0',
          description: ia.description || '',
        }
      })
      const sg = store.createSecurityGroup({ name: r.attrs.name || r.name, description: r.attrs.description || 'Managed by Terraform', vpcId: resolveRef(r.attrs.vpc_id, applied) || '', inbound })
      if (!sg?.id) return refused(sg)
      applied.set(a, { kind: 'sg', ids: [sg.id] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${sg.id}]`]
    }
    if (r.type === 'aws_key_pair') {
      const kp = store.createKeyPair({ name: r.attrs.key_name || r.name, type: 'rsa' })
      applied.set(a, { kind: 'keypair', ids: [kp.name] })
      return [`${fmtAddr(r)}: Creation complete after 0s [id=${kp.name}]`]
    }
    if (r.type === 'aws_vpc') {
      const vpc = store.createVpc({
        name: (r.attrs.tags && r.attrs.tags.Name) || r.name,
        cidr: r.attrs.cidr_block || '10.0.0.0/16',
        tenancy: r.attrs.instance_tenancy || 'default',
      })
      if (!vpc?.id) return refused(vpc)
      applied.set(a, { kind: 'vpc', ids: [vpc.id] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${vpc.id}]`]
    }
    if (r.type === 'aws_subnet') {
      const vpcId = resolveRef(r.attrs.vpc_id, applied) || store.vpcs?.[0]?.id || ''
      const subnet = store.createSubnet({
        vpcId,
        cidr: r.attrs.cidr_block || '10.0.1.0/24',
        az: r.attrs.availability_zone || undefined,
        mapPublicIp: !!r.attrs.map_public_ip_on_launch,
      })
      if (!subnet?.id) return refused(subnet)
      applied.set(a, { kind: 'subnet', ids: [subnet.id] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${subnet.id}]`]
    }
    if (r.type === 'aws_internet_gateway') {
      const igw = store.createInternetGateway({ name: (r.attrs.tags && r.attrs.tags.Name) || r.name })
      const vpcId = resolveRef(r.attrs.vpc_id, applied)
      if (igw?.id && vpcId) store.attachInternetGateway(igw.id, vpcId)
      applied.set(a, { kind: 'igw', ids: [igw?.id || r.name] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${igw?.id || r.name}]`]
    }
    if (r.type === 'aws_route_table') {
      const vpcId = resolveRef(r.attrs.vpc_id, applied) || store.vpcs?.[0]?.id
      const rtb = store.createRouteTable({ vpcId })
      applied.set(a, { kind: 'rtb', ids: [rtb?.id || r.name] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${rtb?.id || r.name}]`]
    }
    if (r.type === 'aws_route') {
      const rtbId = resolveRef(r.attrs.route_table_id, applied)
      const dest = r.attrs.destination_cidr_block || '0.0.0.0/0'
      const target = resolveRef(r.attrs.gateway_id || r.attrs.nat_gateway_id || r.attrs.egress_only_gateway_id, applied)
        || r.attrs.gateway_id || r.attrs.nat_gateway_id || 'igw-local'
      if (rtbId) store.createRoute(rtbId, { dest, target })
      applied.set(a, { kind: 'route', ids: [`${rtbId || 'rtb'}:${dest}`] })
      return [`${fmtAddr(r)}: Creation complete after 0s [id=${dest}]`]
    }
    if (r.type === 'aws_route_table_association') {
      const rtbId = resolveRef(r.attrs.route_table_id, applied)
      const subnetId = resolveRef(r.attrs.subnet_id, applied)
      if (rtbId && subnetId) store.associateRouteTable(rtbId, subnetId)
      applied.set(a, { kind: 'rtb_assoc', ids: [`${rtbId}:${subnetId}`] })
      return [`${fmtAddr(r)}: Creation complete after 0s [id=${subnetId || r.name}]`]
    }
    if (r.type === 'aws_eip') {
      const eip = store.allocateEip()
      applied.set(a, { kind: 'eip', ids: [eip?.allocationId || r.name] })
      return [`${fmtAddr(r)}: Creation complete after 1s [id=${eip?.allocationId || r.name}]`]
    }
    if (r.type === 'aws_nat_gateway') {
      const subnetId = resolveRef(r.attrs.subnet_id, applied)
      const allocationId = resolveRef(r.attrs.allocation_id, applied)
      const nat = store.createNatGateway({ subnetId, allocationId })
      applied.set(a, { kind: 'nat', ids: [nat?.id || r.name] })
      return [`${fmtAddr(r)}: Creation complete after 2s [id=${nat?.id || r.name}]`]
    }
    return [`\x1b[31mError:\x1b[0m ${a}: ${r.type} is not simulated in CloudShell; nothing was created.`]
  }

  // References decide the order: what a resource points at is created before it, and destroyed after it.
  const inDependencyOrder = (resources) => {
    const byAddress = new Map(resources.map((r) => [addr(r), r]))
    const out = []
    const seen = new Set()
    const visit = (r) => {
      if (seen.has(addr(r))) return
      seen.add(addr(r))
      const text = JSON.stringify([r.attrs, r.blocks || []])
      for (const [address, dep] of byAddress) {
        if (address !== addr(r) && new RegExp(`${address.replace('.', '\\.')}(?![\\w-])`).test(text)) visit(dep)
      }
      out.push(r)
    }
    resources.forEach(visit)
    return out
  }

  const signature = (r) => JSON.stringify([r.attrs, r.blocks || []])
  // Arguments that change in place; anything else replaces the resource.
  const IN_PLACE = { aws_instance: ['instance_type', 'tags'], aws_security_group: ['ingress', 'description'] }
  const fixedPart = (r) => {
    const mutable = IN_PLACE[r.type] || []
    const attrs = Object.fromEntries(Object.entries(r.attrs).filter(([k]) => !mutable.includes(k)))
    return JSON.stringify([attrs, (r.blocks || []).filter((b) => !mutable.includes(b.key))])
  }

  const changesFor = (resources) => {
    const wanted = new Map(resources.map((r) => [addr(r), r]))
    const out = { add: [], update: [], replace: [], remove: [] }
    for (const [address, rec] of applied) if (!wanted.has(address)) out.remove.push([address, rec])
    for (const r of inDependencyOrder(resources)) {
      const rec = applied.get(addr(r))
      if (!rec) out.add.push(r)
      else if (rec.signature && rec.signature !== signature(r)) {
        if (IN_PLACE[r.type] && rec.fixed === fixedPart(r)) out.update.push(r)
        else out.replace.push(r)
      }
    }
    return out
  }

  const create = (r) => {
    const lines = applyResource(r)
    const rec = applied.get(addr(r))
    if (rec) Object.assign(rec, { signature: signature(r), fixed: fixedPart(r) })
    return lines
  }

  const update = (r) => {
    const rec = applied.get(addr(r))
    if (r.type === 'aws_instance') {
      for (const id of rec.ids) {
        const res = store.changeInstanceType(id, r.attrs.instance_type || 't3.micro')
        if (res?.ok === false) return [`\x1b[31mError:\x1b[0m ${addr(r)}: ${res.error?.str || res.error}`]
        if (r.attrs.tags) store.setInstanceTags(id, r.attrs.tags)
      }
    } else {
      const inbound = (r.blocks || []).filter((b) => b.key === 'ingress').map((b) => {
        const ia = parseBody(b.body).attrs
        return {
          type: 'Custom', protocol: ia.protocol || 'tcp', from: Number(ia.from_port) || 0, to: Number(ia.to_port) || 0,
          source: (Array.isArray(ia.cidr_blocks) ? ia.cidr_blocks[0] : ia.cidr_blocks) || '0.0.0.0/0', description: ia.description || '',
        }
      })
      store.setSgRules(rec.ids[0], 'inbound', inbound)
    }
    Object.assign(rec, { signature: signature(r), fixed: fixedPart(r) })
    return [`${fmtAddr(r)}: Modifications complete after 2s [id=${rec.ids[0]}]`]
  }

  // Returns the console's refusal, or null once the resource is gone.
  const remove = (rec) => {
    const id = rec.ids[0]
    let res = null
    if (rec.kind === 'instance') {
      res = store.instanceAction(rec.ids, 'terminate')
      // Terraform waits for termination before it removes what the instance used.
      if (res?.ok !== false) store.completeTermination(rec.ids)
    } else if (rec.kind === 'bucket') res = store.deleteBucket(id)
    else if (rec.kind === 'sg') res = store.deleteSecurityGroup(id)
    else if (rec.kind === 'keypair') res = store.deleteKeyPair(id)
    else if (rec.kind === 'vpc') res = store.deleteVpc(id)
    else if (rec.kind === 'subnet') res = store.deleteSubnet(id)
    else if (rec.kind === 'igw') {
      store.detachInternetGateway(id)
      res = store.deleteInternetGateway(id)
    } else if (rec.kind === 'rtb') res = store.deleteRouteTable(id)
    else if (rec.kind === 'route') {
      const [rtbId, dest] = [id.slice(0, id.indexOf(':')), id.slice(id.indexOf(':') + 1)]
      res = store.deleteRoute(rtbId, dest)
    } else if (rec.kind === 'rtb_assoc') {
      const [rtbId, subnetId] = id.split(':')
      res = store.disassociateRouteTable(rtbId, subnetId)
    } else if (rec.kind === 'eip') res = store.releaseEip(id)
    else if (rec.kind === 'nat') res = store.deleteNatGateway(id)
    return res?.ok === false ? String(res.error?.str || res.error) : null
  }

  // Newest first, and go round again while something could still be removed: a dependent frees what it used.
  const removeAll = (entries) => {
    const lines = []
    let pending = [...entries].reverse()
    let n = 0
    let errors = new Map()
    for (let progressed = true; progressed && pending.length;) {
      progressed = false
      errors = new Map()
      pending = pending.filter(([address, rec]) => {
        const error = remove(rec)
        if (error) { errors.set(address, error); return true }
        applied.delete(address)
        lines.push(`${address}: Destruction complete after 1s`)
        n += 1
        progressed = true
        return false
      })
    }
    errors.forEach((error, address) => lines.push(`\x1b[31mError:\x1b[0m ${address}: ${error}`))
    return { lines, n, failed: errors.size }
  }

  // The passed `store` is a zustand snapshot; its action methods stay bound and
  // mutate correctly, but its data arrays go stale after a `set`. For reads that
  // must reflect just-applied resources (e.g. `state show`), pull the live state
  // off the shared singleton, falling back to the snapshot for custom mocks.
  const liveStore = () => {
    try { return useAwsStore.getState() } catch { return store }
  }

  // Render `terraform state show <addr>` as a real resource block, reading the
  // live attributes back out of the AWS store for whatever this session applied.
  const showResource = (address) => {
    const rec = applied.get(address)
    if (!rec) {
      return [`\x1b[31mError:\x1b[0m No instance found for ${address || '<address>'}`,
        'Run `terraform state list` to see resources tracked in state.']
    }
    const live = liveStore()
    const attrs = []
    if (rec.kind === 'instance') {
      const inst = (live.instances || []).find((i) => i.id === rec.ids[0])
      if (inst) {
        attrs.push(['id', inst.id], ['ami', inst.amiId], ['instance_type', inst.type],
          ['availability_zone', inst.az], ['private_ip', inst.privateIp || ''],
          ['public_ip', inst.publicIp || ''], ['key_name', inst.keyName || ''],
          ['subnet_id', inst.subnetId || ''], ['instance_state', inst.state])
      }
    } else if (rec.kind === 'bucket') {
      const b = (live.s3Buckets || []).find((x) => x.name === rec.ids[0])
      if (b) attrs.push(['id', b.name], ['bucket', b.name], ['region', b.region])
    } else if (rec.kind === 'sg') {
      const sg = (live.securityGroups || []).find((x) => x.id === rec.ids[0])
      if (sg) attrs.push(['id', sg.id], ['name', sg.name], ['vpc_id', sg.vpcId || ''],
        ['description', sg.description || ''])
    } else if (rec.kind === 'keypair') {
      attrs.push(['id', rec.ids[0]], ['key_name', rec.ids[0]])
    }
    const [type, name] = address.split('.')
    const lines = [`# ${address}:`, `resource "${type}" "${name}" {`]
    for (const [k, v] of attrs) lines.push(`    ${k} = "${v}"`)
    lines.push('}')
    return lines
  }

  return {
    isTerraform: true,
    // run(args) returns a string[] of output lines (current terminal-bridge
    // contract). run(args, onWrite) is the streamed variant: `apply` pushes
    // each line through onWrite as the work happens and returns []. Any other
    // subcommand ignores onWrite and returns its array unchanged, so passing a
    // callback is always safe and fully backward-compatible.
    run(args, onWrite) {
      // Strip Terraform GLOBAL options that legally precede the subcommand
      // (`terraform -chdir=DIR apply`, `terraform -help`). Without this a learner
      // typing the documented `-chdir=` form hit a bogus "no command" error.
      let argv = Array.isArray(args) ? args.slice() : []
      while (argv.length && /^-/.test(argv[0]) && argv[0] !== '-help' && argv[0] !== '--help'
        && argv[0] !== '-version' && argv[0] !== '--version') {
        argv = argv.slice(1) // e.g. -chdir=/root (dir is irrelevant in the sim)
      }
      const sub = argv[0]
      const rest = argv.slice(1)
      if (!sub || sub === '-help' || sub === '--help' || sub === 'help') {
        return [
          'Usage: terraform [global options] <subcommand> [args]',
          '',
          'Common commands:',
          '  init        Prepare your working directory for other commands',
          '  validate    Check whether the configuration is valid',
          '  plan        Show changes required by the current configuration',
          '  apply       Create or update infrastructure',
          '  destroy     Destroy previously-created infrastructure',
          '  fmt         Reformat your configuration in the standard style',
          '  output      Show output values from your root module',
          "  show        Show the current state or a saved plan",
          "  state       Advanced state management (e.g. 'state list')",
          '  providers   Show the providers required for this configuration',
          '  workspace   Workspace management',
          '  refresh     Update the state to match remote systems',
        ]
      }
      if (sub === 'version' || sub === '-version' || sub === '--version') return TF_VERSION.split('\n')
      if (sub === 'fmt') return rest.includes('-check') ? [] : ['main.tf']
      if (sub === 'init') {
        return [
          '\x1b[1mInitializing the backend...\x1b[0m',
          '\x1b[1mInitializing provider plugins...\x1b[0m',
          '- Finding hashicorp/aws versions matching ">= 5.0"...',
          '- Installing hashicorp/aws v5.40.0...',
          '- Installed hashicorp/aws v5.40.0 (signed by HashiCorp)',
          '',
          '\x1b[32mTerraform has been successfully initialized!\x1b[0m',
        ]
      }
      if (sub === 'validate') {
        const { empty } = planFromConfig()
        if (empty) return ['\x1b[31m╷', '│ Error: No configuration files', '│', "│ No .tf files found in the current directory.", '╵\x1b[0m']
        return ['\x1b[32mSuccess!\x1b[0m The configuration is valid.']
      }
      if (sub === 'plan') {
        const { resources, empty } = planFromConfig()
        if (empty) return ['\x1b[31mError: No configuration files found.\x1b[0m']
        const { add, update: changed, replace, remove: gone } = changesFor(resources)
        const lines = ['Terraform used the selected providers to generate the following execution plan.', 'Resource actions are indicated with the following symbols:', '  \x1b[32m+\x1b[0m create', '']
        add.forEach((r) => {
          lines.push(`  \x1b[32m+\x1b[0m resource "${r.type}" "${r.name}" {`)
          Object.entries(r.attrs).slice(0, 6).forEach(([k, v]) => {
            if (typeof v === 'object') return
            lines.push(`      \x1b[32m+\x1b[0m ${k} = "${v}"`)
          })
          lines.push('    }')
        })
        changed.forEach((r) => lines.push(`  ~ ${addr(r)} will be updated in-place`))
        replace.forEach((r) => lines.push(`-/+ ${addr(r)} must be replaced`))
        gone.forEach(([address]) => lines.push(`  - ${address} will be destroyed`))
        lines.push('')
        lines.push(`\x1b[1mPlan:\x1b[0m ${add.length + replace.length} to add, ${changed.length} to change, ${gone.length + replace.length} to destroy.`)
        return lines
      }
      if (sub === 'apply') {
        const { resources, empty } = planFromConfig()
        if (empty) return ['\x1b[31mError: No configuration files found.\x1b[0m']
        const { add, update: changed, replace, remove: gone } = changesFor(resources)
        if (!add.length && !changed.length && !replace.length && !gone.length) {
          return ['\x1b[1mNo changes.\x1b[0m Your infrastructure matches the configuration.', '', '\x1b[32mApply complete! Resources: 0 added, 0 changed, 0 destroyed.\x1b[0m']
        }
        const lines = []
        // With an onWrite callback the lines stream as the work happens; otherwise they are returned.
        const emit = typeof onWrite === 'function' ? (l) => onWrite(`${l}\r\n`) : (l) => lines.push(l)
        const old = removeAll([...gone, ...replace.map((r) => [addr(r), applied.get(addr(r))])])
        old.lines.forEach(emit)
        let added = 0
        let modified = 0
        let failed = old.failed
        for (const r of inDependencyOrder([...add, ...replace])) {
          if (applied.has(addr(r))) continue // a replacement whose old resource could not be removed
          emit(`${fmtAddr(r)}: Creating...`)
          create(r).forEach(emit)
          if (applied.has(addr(r))) added += 1
          else failed += 1
        }
        for (const r of changed) {
          update(r).forEach(emit)
          if (applied.get(addr(r)).signature === signature(r)) modified += 1
          else failed += 1
        }
        emit('')
        emit(failed
          ? `Apply finished with ${failed} error(s). Resources: ${added} added, ${modified} changed, ${old.n} destroyed.`
          : `\x1b[32mApply complete!\x1b[0m Resources: ${added} added, ${modified} changed, ${old.n} destroyed.`)
        emit('Run `aws ec2 describe-instances` or open the EC2 / S3 console to see them.')
        return lines
      }
      if (sub === 'destroy') {
        if (!applied.size) return ['\x1b[1mNo changes.\x1b[0m No objects need to be destroyed.', '', '\x1b[32mDestroy complete! Resources: 0 destroyed.\x1b[0m']
        const { lines, n, failed } = removeAll([...applied])
        return [...lines, '', failed
          ? `Destroy finished with ${failed} error(s). Resources: ${n} destroyed.`
          : `\x1b[32mDestroy complete!\x1b[0m Resources: ${n} destroyed.`]
      }
      if (sub === 'state') {
        if (rest[0] === 'list') return Array.from(applied.keys())
        if (rest[0] === 'show') {
          const addr = rest[1]
          if (!addr) return ['\x1b[31mError:\x1b[0m Exactly one argument expected.', 'Usage: terraform state show ADDRESS']
          return showResource(addr)
        }
        return ['Usage: terraform state <subcommand> [options] [args]', '', 'Subcommands:', '  list   List resources in the state', '  show   Show a resource in the state']
      }
      // `terraform show` (no state) prints the whole applied state.
      if (sub === 'show') {
        const addrs = Array.from(applied.keys())
        if (!addrs.length) return ['The state file is empty. No resources are represented.']
        const lines = ['# terraform.tfstate', '']
        addrs.forEach((a) => { lines.push(...showResource(a), '') })
        return lines
      }
      if (sub === 'refresh') {
        const n = applied.size
        return [`\x1b[32mApply complete!\x1b[0m Resources: 0 added, 0 changed, 0 destroyed.`,
          n ? `Refreshed ${n} resource(s) in state.` : 'Empty or non-existent state, no refresh needed.']
      }
      if (sub === 'providers') {
        return ['Providers required by configuration:', '.', '└── provider[registry.terraform.io/hashicorp/aws] >= 5.0']
      }
      if (sub === 'workspace') {
        if (rest[0] === 'show') return ['default']
        if (rest[0] === 'list') return ['* default']
        if (rest[0] === 'new' || rest[0] === 'select') return [`Switched to workspace "${rest[1] || 'default'}".`]
        return ['Usage: terraform workspace <list|show|new|select> [name]']
      }
      if (sub === 'output') {
        const { outputs } = planFromConfig()
        const asJson = rest.includes('-json')
        if (!outputs.length) {
          return asJson ? ['{}'] : ['\x1b[33mWarning:\x1b[0m No outputs found']
        }
        if (asJson) {
          const obj = {}
          outputs.forEach((o) => { obj[o.name] = { sensitive: false, type: 'string', value: o.attrs.value ?? '' } })
          return JSON.stringify(obj, null, 2).split('\n')
        }
        // `terraform output NAME` prints just that value (quoted), like the real CLI.
        const named = rest.find((a) => !a.startsWith('-'))
        if (named) {
          const o = outputs.find((x) => x.name === named)
          return o ? [`"${o.attrs.value ?? ''}"`] : [`\x1b[31mError:\x1b[0m Output "${named}" not found`]
        }
        return outputs.map((o) => `${o.name} = "${o.attrs.value ?? ''}"`)
      }
      return [`Terraform has no command named "${sub}".`, 'Run "terraform -help" to see available commands.']
    },
  }
}
