# Change enablement and the ITIL records

Everything here is a simulation: approvers are invented colleagues, shown as simulated, and nothing runs on real systems.

## Where the rule applies

Scored labs are company systems. Practice labs, coding labs, playgrounds, lesson consoles of their own and code or
query technologies (and the Git track, the learner's own repository) are the learner's sandbox and never ask.

The rule is applied at the two places a learner acts: the terminal's line guard (every simulated terminal) and the
console action route (every console). Both call `apps.itsm.change.require`. Faults and the teams that fulfil tickets
call the engines directly and are not held, except for what a scenario declares.

## Relaxing it (desktop app)

Enforced is the default. Settings has "Change control in labs: Relaxed" (`change_mode` in the app's config): a major action
in a lab then runs without a change, and the incident records that it did. No approval is created. The lab's change
button reads "Change control relaxed". Company changes and drills on the Service operations page are not affected.

The first lab under change control explains it once. "Draft it for me" fills a change from the incident for the learner
to read, edit and submit; nothing is submitted until they do.

## Catalogue (`apps/itsm/policy.py`)

| Needs an approved change | Pre-approved (runs at once, logged with the policy id) |
|---|---|
| reboot, reset, drain | STD-001 restart or stop one service that is not a database |
| power off, shut down | STD-002 release through the pipeline or orchestrator |
| patch, upgrade, firmware | STD-003 return to the previous release |
| delete or destroy infrastructure | STD-004 add capacity |
| firewall and security rules | STD-005 unlock an account or reset its password |
| network configuration | |
| access rights | |
| production database changes | |
| storage failover or reduction | |
| configuration file edits and scripts that change the system | |

Per technology: Linux, Windows and network terminals; vSphere, datacenter/BMC, bare metal/MAAS and GPU fleets (power,
firmware, disks); AWS, Azure, GCP and OpenStack consoles and CLIs (instances, security rules, routes, IAM, deletion,
database failover); Kubernetes and OpenShift (drain, delete namespace/node/volume/CRD/project, RBAC, SCC); Docker
(volumes, swarm service/stack/node removal); Terraform destroy; databases, including Redis (flush, CONFIG SET,
replication, ACL, restart); PAN-OS commit; the AI platform (deployment delete, gateway route and key revoke).
Restarting or shutting down an ESXi host is held the same way in vCenter, with `esxcli system shutdown`, and on the
data center floor's server console.

A scenario's `itsm_config.change_required` removes pre-approval for the classes it lists.

A configuration file is one under `/etc`, `/boot`, a unit directory or an application's `conf` directory, written by a
command, a redirect, an editor or a console (`apps/itsm/config_changes.py`). A script is read before it runs and held
when what it does would be held, or when it writes outside the scratch and personal directories. Reading is free.

## Flow

1. The action is refused and says how to raise the change.
2. `chg raise [--wait] actions=...` in a terminal, or Raise change in a console. Fields not given are prefilled.
3. Risk and impact are scored from the CMDB. The service owner approves; high risk adds the change manager and CAB;
   access and firewall changes add security. A weak plan or backout is sent back; a planned start in the month-end
   freeze is rejected. The learner cannot approve.
4. `chg start`, do the work, verify, `chg close CHG 'what you checked'` (`--failed` records a failed change and points
   to the backout). `--wait` does step 3 and starts at once.
5. Emergency changes need a live priority 1 or 2 incident and the duty manager.

A change that names systems (`ci=`) does not cover another CMDB item.

## Calendar collisions

Two changes to the same system in overlapping windows collide. In one environment the later one is rejected; across
labs, which share nothing, it is approved with a warning.

## Company changes

A change to the company itself belongs to no lab: it is raised on the Service operations page, on its own or from a
company incident, and names configuration items. A failure drill that takes something down or degrades it, and a change
of asset lifecycle, need one that is approved, in its window and names the item. Putting things back is not held.
Drills also reach running environments that are not scored. A scored lab opens its incident when it starts, so seeded
faults are on record. Two or more incidents on one item with no problem record are suggested as a problem.

## Other modules

- `change.require(session_id, [classes], target)` returns a refusal or None.
- `change.raise_for_session(session_id, payload, user=...)` raises a prefilled change.
- `change.record_event(session_id, text)` writes to the incident's audit trail.

## Product labs

The subcommands of the product labs are not in the command patterns above. Each declares whether it reads or changes, and
`labs/tracks/product_company.change_class` gives a changing one its class: removal is `delete`; reboot, drain and host
maintenance are `reboot`; upgrades and remediation are `patch`; security rules, identity, network and failover commands
their own classes; restart, scale and rollback are pre-approved; everything else is `config`. The terminal door and the
Windows console ask for it like any other class.

## Topic labs

A topic lab (`labs/tracks/dev_*.py`) works on a project folder, so its commands are not what changes the company. Each
declares its work (`change=` on the lab): the class of change its editable files are the live settings of (database
objects, proxy, monitoring, identity, firewall, mesh, Vault ...), or none for code, analysis and plans, which change no
running system until a pipeline releases them. Writing a live file, by a command, a redirect or the editor, needs that
change; for the two data loads (`apply=`) running the load does, from a script too. A script or program that writes a
live file is not refused before it runs: the terminal compares the live files after the line, puts them back when there
is no approved change and says so (what else the line did stays done).

## Lab text

`apps/itsm/lab_changes.json` lists the labs whose own solution needs a change; their solution, hints and walkthrough
carry the step. Regenerate it after changing lab solutions:

    python tools/verify_labs.py --all --record-changes
    python tools/build_change_steps.py build/labverify/results.json

## Design decisions

- Doors, not engines: engines are also driven by faults and ticket fulfilment, which are not learner changes.
- A company system is a scored lab. A rule that stops a Python exercise or a playground would only confuse.
- Routine, reversible work is pre-approved, as a real company would: a normal change for every `systemctl restart`
  would bury the learning.
- Removing containers, pods, images, snapshots or monitoring rules is not "delete": they are disposable or housekeeping.
- On network devices, entering configuration mode is the change.
- Reboot and power off at a GRUB, initramfs, rescue or emergency prompt are not held: the system is already down.
- A change covers the lab unless it names systems, so a fix on a second node is not refused.
- One lab's change never blocks another lab, so calendar collisions between labs are not rejected.
- The change step comes from one generated table, not from edits to every lab file.
