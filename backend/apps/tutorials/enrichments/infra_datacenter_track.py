"""Datacenter track: management controllers, rack power, hardware triage and feed redundancy."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-datacenter-bmc-power": Entry(
        explain="""A baseboard management controller (BMC) is a small computer soldered to the server board, with its own processor, firmware and network address. It runs from standby power, so it answers as long as the server is plugged in, even when the main CPUs are off or the operating system is hung. Vendors package it as iDRAC (Dell), iLO (HPE), XClarity Controller (Lenovo) and similar.

#### Two ways to talk to it

**IPMI** is the older protocol; `ipmitool` speaks it locally through a kernel driver or remotely with `-I lanplus` over UDP 623. **Redfish** is the newer DMTF standard: HTTPS and JSON, with proper sessions and roles. Prefer Redfish for automation and disable IPMI over LAN where nothing needs it, because IPMI 2.0 authentication has a known design weakness that lets an attacker who reaches the port retrieve a password hash for offline cracking.

#### What a power action really does

`power off` cuts power like holding the button: the filesystem gets no warning. `power soft` asks the operating system to shut down through ACPI. `power cycle` turns off then on; `power reset` pulses the reset line. Choose the gentlest one that can work. A hung kernel ignores a soft shutdown, which is when the hard options are justified.

#### Before and after

Identify the chassis (serial number against the ticket, identify light for the person on site), read the system event log for why it went down, then act. Afterwards, confirm the operating system and service came back, not merely that the chassis reports on. Keep BMCs on a separate management network reachable only from jump hosts: anyone who controls a BMC controls the machine, including its console and boot media.""",
        diagram="""admin / automation
      |  VPN -> jump host
      v
management VLAN ----> BMC  (standby power, own IP, own accounts)
                       |-- power on/off/reset --> host board
                       |-- sensors, event log, FRU inventory
                       '-- serial over LAN / virtual media --> console, OS install
production VLAN ----> host NICs (a separate path; may be down)""",
        example="""At 02:10 monitoring reports `web07` unreachable. Ping to the host fails but the BMC answers, so the network to the rack is fine. Chassis status says power is off and the last event was a power supply input loss. That changes the question from "why did Linux crash" to "why did it lose power". The second supply shows no fault, so the server should have ridden through; both cords turn out to be in the same PDU. Power the server on now, then raise a ticket to move one cord to the other feed.

Illustrative output (not captured from a live system):

```bash
$ ipmitool -I lanplus -H web07-bmc.example.com -U ops -E chassis power status
Chassis Power is off
$ ipmitool -I lanplus -H web07-bmc.example.com -U ops -E sel elist | tail -2
  4a | 12/29/2026 | 02:08:41 | Power Supply PSU1 | Power Supply AC lost | Asserted
  4b | 12/29/2026 | 02:08:41 | Power Unit Pwr Unit | Power off/down | Asserted
$ ipmitool -I lanplus -H web07-bmc.example.com -U ops -E chassis power on
Chassis Power Control: Up/On
```

`-E` reads the password from the `IPMI_PASSWORD` environment variable, which keeps it out of the process list and shell history.""",
        commands="""ipmitool chassis status                 # power state, last power event, any fault flags
ipmitool sel elist                      # hardware event log with readable names and times
ipmitool sdr type Temperature           # inlet and CPU temperatures against thresholds
ipmitool chassis identify 60            # blink the locator LED for the technician
ipmitool chassis power soft             # ask the OS to shut down cleanly
ipmitool sol activate                   # serial console when the network stack is dead
curl -sk -u ops https://bmc.example.com/redfish/v1/Systems   # Redfish inventory entry point""",
        failures=(
            ("Error: Unable to establish IPMI v2 / RMCP+ session", "Ping the BMC address, confirm UDP 623 is open from your jump host, and confirm IPMI over LAN is enabled", "Fix the management network path or enable IPMI over LAN for that account"),
            ("Chassis reports on but the operating system never answers", "Open serial over LAN or the virtual console and watch the boot", "Read the console and repair the boot problem, such as disk order or a filesystem check"),
            ("Power on is accepted and the server powers off again within seconds", "Read the event log for power supply, temperature or voltage assertions", "Clear the underlying power or thermal fault before powering on again"),
            ("Redfish or IPMI login fails after a board replacement", "Compare the new board serial and BMC settings with the record", "Reapply the BMC network and account configuration from automation"),
        ),
        real="""Provisioning systems (MAAS, Ironic, Foreman) use the BMC to set one-time network boot, power the machine on and install it, and Ansible's Redfish modules push BMC users, NTP and syslog settings so no box keeps factory credentials. BMC accounts are tied to a directory where the vendor supports it, with a local break-glass password held in a vault. Temperature, power supply and fan events are forwarded by SNMP traps or Redfish events, or scraped with an IPMI exporter into Prometheus. BMC firmware is patched on its own schedule, because it is a full network-facing computer. Power actions on production hosts go through a change or incident ticket that names the serial number, and the load balancer or Kubernetes drain happens before any planned reboot.""",
        quiz=(
            ("The operating system is completely hung. Why can the BMC still power cycle the server?", "It has its own processor and standby power, independent of the host", ("It runs as a privileged service inside the host kernel", "It shares the host network stack with higher priority", "The hypervisor forwards the request to the hardware"), "The BMC does not depend on anything running on the host."),
            ("Which action gives the operating system a chance to flush and unmount?", "A soft shutdown through ACPI", ("A hard power off", "A reset pulse", "A power cycle"), "The other three cut or reset the hardware without asking."),
            ("Why should BMCs not sit on the same network as user traffic?", "Control of a BMC is control of the whole machine", ("BMC traffic would saturate user links", "BMCs cannot use routed addresses", "IPMI only works without a router"), "Console, power and boot media are all available through it."),
        ),
    ),
    "track-datacenter-rack-power-budget": Entry(
        explain="""Every rack has a power limit set by the circuit feeding its PDUs, and usually a cooling limit as well. Free rack units say nothing about either. A budget adds the draw of everything installed and compares it with what the circuit may carry continuously.

#### Converting a circuit into usable watts

Single phase: volts x amps. Three phase: 1.732 x line-to-line volts x amps. In North American practice a breaker carries continuous load at no more than 80 percent of its rating, so a 208 V, 30 A single-phase feed gives 208 x 30 x 0.8 = about 5.0 kW, and a three-phase one about 8.6 kW. Other regions have their own derating rules; use the figure your facilities team publishes.

#### Which number to use per server

The power supply label is the most the supply can deliver, far above what a server normally draws, so planning from labels strands capacity. An idle measurement is too optimistic. Use measured draw at realistic peak load (PDU outlet metering, BMC power readings), or the vendor's power calculator for the exact configuration before hardware arrives.

#### Redundant feeds halve the budget

With A and B feeds, each normally carries about half. When one fails, the other takes everything, so the total must fit on **one** feed. Heat matches power: every watt drawn becomes 3.41 BTU per hour that cooling must remove, which is why a dense GPU rack can be power-legal yet thermally impossible in a room designed for a few kilowatts per rack. Three-phase loads should also be balanced across phases, since one overloaded phase trips even when the rack total looks fine.""",
        diagram="""utility -> ATS/generator -> UPS A -> PDU A --.
                                              >-- server PSU1 / PSU2
utility -> ATS/generator -> UPS B -> PDU B --'

rack budget check:
  sum(peak watts of every device)  <=  usable watts of ONE feed
  heat (BTU/h) = watts x 3.41      <=  cooling available to the row""",
        example="""Rack r02 holds 18 servers planned at 700 W: 12,600 W. Its limit is 11,000 W, so it is 1,600 W over. Moving three servers out leaves 15 x 700 = 10,500 W, legal but with 500 W spare, so r02 takes nothing more. r01 has 11,000 - 8,400 = 2,600 W spare, room for exactly three 700 W servers (2,100 W) with 500 W left. Before moving anything, measure: if the 700 W figure is a label estimate and the real peak is 520 W, r02 draws 9,360 W and no move is needed.

Illustrative output (not captured from a live system):

```bash
$ awk -F, 'NR>1 {t=$2*$3; printf "%s used=%d spare=%d\\n",$1,t,$4-t}' /srv/dc/racks.csv
r01 used=8400 spare=2600
r02 used=12600 spare=-1600
r03 used=11200 spare=-200
$ ipmitool dcmi power reading | grep -i instantaneous
    Instantaneous power reading:                   512 Watts
```

r03 is only 200 W over, but eight 1,400 W machines are the lumpy case: removing one frees 1,400 W, and it has to go somewhere with that much room. None of the other racks has it after r02 is fixed, so the answer is a bigger circuit or a new rack.""",
        commands="""ipmitool dcmi power reading                          # current, minimum, maximum and average draw (DCMI capable BMCs)
ipmitool sdr type "Power Supply"                     # both supplies present and healthy
awk -F, 'NR>1 {s+=$2*$3} END {print s}' racks.csv    # total planned load across the room
nvidia-smi --query-gpu=power.draw,power.limit --format=csv   # per GPU draw against its cap
curl -sk -u ops https://bmc.example.com/redfish/v1/Chassis   # Redfish entry point; power data sits under each chassis""",
        failures=(
            ("Breaker trips although the rack total is under the limit", "Read per-phase and per-bank current on the PDU", "Rebalance servers across phases and PDU banks"),
            ("Draw jumps far above plan after a software change", "Compare PDU history before and after; check GPU and CPU power profiles", "Budget from peak workload and apply a power cap where the hardware supports it"),
            ("Servers throttle while electrical headroom remains", "Read inlet temperatures at the top of the rack", "Fix airflow with blanking panels and containment or lower rack density"),
            ("Spreadsheet says there is room but the PDU alarms", "Audit the rack against the inventory for unrecorded devices", "Correct the inventory and require a record before any device is powered"),
        ),
        real="""Capacity lives in a DCIM tool or NetBox, where each device carries a power figure and each rack its feed rating; the procurement request is refused if the rack would exceed it. Metered PDUs report over SNMP and are graphed in Prometheus or the DCIM, with a warning when a feed passes the level it could not absorb after a failover and a page near breaker rating. Change tickets for new hardware name the rack, the outlets on both PDUs and the expected watts. Provisioning (MAAS, Ansible) applies BIOS power profiles so identical servers behave identically. GPU clusters change the planning unit from servers per rack to racks per power budget, and facilities joins the design before the hardware order.""",
        quiz=(
            ("A 208 V 30 A single-phase circuit with an 80 percent continuous rule can carry about how much?", "About 5.0 kW", ("About 6.2 kW", "About 8.6 kW", "About 3.1 kW"), "208 x 30 x 0.8 = 4,992 W."),
            ("Why is the power supply label a poor planning figure?", "It states what the supply can deliver, not what the server draws", ("It excludes the fans entirely", "It is measured at idle only", "It applies to one phase only"), "Labels overstate draw and strand capacity."),
            ("A rack draws 9 kW split over A and B feeds, each able to carry 8 kW. Is it safe?", "No, after losing one feed the other cannot carry 9 kW", ("Yes, each feed carries only 4.5 kW", "Yes, the UPS makes up the difference", "No, because two feeds may never share load"), "The budget is the capacity of one feed."),
        ),
    ),
    "track-datacenter-thermal-disk-triage": Entry(
        explain="""A hardware alert is a claim from a sensor or a driver. Triage decides which component is at fault, how urgent it is, and whether data is at risk, before anyone touches the machine.

#### Evidence sources, from the outside in

The BMC event log records what the board saw: temperature thresholds, fan failures, power supply faults, memory ECC events. Sensors show the current values. The kernel log shows what the operating system experienced, such as I/O errors and link resets. SMART or the NVMe health log shows what the drive says about itself. The RAID layer says whether redundancy is intact. Agreement between two sources is much stronger than any one.

#### Reading heat

High inlet temperature on several servers means the room or rack: cooling unit, missing blanking panels, hot air recirculating. A normal inlet with one hot CPU means that server: failed fan, blocked heatsink, bad paste. Fans at full speed with normal temperatures often means they are compensating.

#### Reading disks

On spinning and SATA drives, reallocated sectors that keep rising, and any pending or offline-uncorrectable sectors, are the warnings that matter. On NVMe look at the critical warning byte, media errors and percentage used. A PASSED overall health result does not prove a drive is good; many failing drives pass it.

#### Order of work

Protect data first: confirm redundancy and a recent backup. Then replace one component at a time, identifying it by serial number, and verify the rebuild finishes. A rebuild reads every surviving drive hard, which is exactly when a second weak drive shows itself.""",
        diagram="""alert
  |-- BMC: ipmitool sel / sdr    (temperature, fan, PSU, ECC)
  |-- kernel: journalctl -k      (I/O error, link reset, throttling)
  |-- drive: smartctl / nvme     (pending, reallocated, media errors)
  '-- array: mdadm / RAID tool   (degraded? rebuilding?)
             |
             v
  data safe? -> identify by serial -> replace one -> watch rebuild -> close""",
        example="""An alert says `sdb` has I/O errors on a database replica. The kernel log confirms read errors on one disk, SMART shows 24 pending sectors, and the mirror is still clean because the kernel has been reading good copies from `sda`. So there is no data loss yet, but no time to waste. Record the serial number, take a fresh backup check, fail and remove the drive from the array, light its locator, swap, partition the new drive to match and add it back.

Illustrative output (not captured from a live system):

```bash
$ cat /proc/mdstat
md0 : active raid1 sdb1[1] sda1[0]
      976630464 blocks super 1.2 [2/2] [UU]
$ sudo smartctl -A /dev/sdb | egrep 'Reallocated|Pending|Uncorrect'
  5 Reallocated_Sector_Ct   ...   8
197 Current_Pending_Sector  ...   24
198 Offline_Uncorrectable   ...   3
$ sudo smartctl -i /dev/sdb | grep -i serial
Serial Number:    WD-EXAMPLE123
```

The device name can change across reboots, so the ticket for the on-site technician quotes the serial and slot, never just `sdb`.""",
        commands="""ipmitool sel elist                          # when did the hardware first complain
ipmitool sdr type Fan                       # a fan at zero RPM or out of range
journalctl -k -p err --since -24h           # I/O errors, resets, machine check messages
sudo smartctl -a /dev/sdb                   # attributes, error log, self-test history
sudo nvme smart-log /dev/nvme0              # critical_warning, media_errors, percentage_used
cat /proc/mdstat                            # [UU] healthy, [U_] degraded, rebuild progress
sudo mdadm /dev/md0 --fail /dev/sdb1 --remove /dev/sdb1   # only after confirming the other member is good""",
        failures=(
            ("blk_update_request: I/O error, dev sdb", "smartctl attributes and the RAID state", "Replace the drive after confirming the surviving copy is healthy"),
            ("CPU clock throttled, temperature above threshold", "Compare inlet temperature with neighbouring servers and check fan RPM", "Replace the failed fan or reseat the heatsink on that server"),
            ("Several servers in one rack report high inlet temperature together", "Check the cooling unit, containment and open rack spaces", "Restore cooling and airflow for the rack before touching any server"),
            ("The wrong drive was pulled and the array went offline", "Compare the pulled serial with the serial in the ticket", "Reinsert the good drive, stop writes and recover the array before retrying"),
        ),
        real="""node_exporter's hwmon and mdadm collectors, a SMART exporter and IPMI or Redfish events feed Prometheus or the monitoring system; alerts create a ticket with host, serial, slot and warranty status already filled from the asset database. Vendors usually want their own diagnostic bundle before shipping a part, so collect it early. In Kubernetes, cordon and drain the node before hardware work; for a database, fail over the primary first. Ceph and similar systems tolerate a failed disk by re-replicating, so the runbook there is different from a local mirror: mark the device out and let the cluster heal. Fleet operators track failure rates by drive model and firmware, which turns individual tickets into a firmware rollout or a proactive replacement.""",
        quiz=(
            ("SMART overall health says PASSED but pending sectors are rising. What do you conclude?", "The drive is suspect and should be planned for replacement", ("The drive is healthy and the alert can close", "The filesystem must be at fault", "The controller cable is certainly bad"), "The overall verdict often stays PASSED while sectors fail."),
            ("Six servers in one rack overheat at the same minute. Where do you look first?", "Rack cooling and airflow", ("Each server's thermal paste", "The kernel versions", "The disk health of all six"), "A shared symptom points at a shared cause."),
            ("Why identify a failed drive by serial number rather than device name?", "Device names can change, serial numbers do not", ("Serial numbers show the RAID level", "Device names are hidden from technicians", "The array ignores device names"), "sdb today may be sdc after a reboot."),
        ),
    ),
    "track-datacenter-feed-loss-check": Entry(
        explain="""Dual feeds protect a rack only if two conditions hold: every device can run from either feed, and the surviving feed can carry the whole load. Both are easy to lose as racks fill up, and neither shows until a feed actually fails.

#### The arithmetic

In normal running the load splits roughly evenly. When feed A drops, feed B must supply A's share plus its own. So the test is `feed_a + feed_b <= rating of one feed`. Equivalently, each feed should stay under half of its usable rating. A rack with 6.3 kW and 6.1 kW on two 11 kW feeds looks comfortable on each and needs 12.4 kW on one after a failure: the second breaker trips and the rack goes dark, which is worse than having had no second feed, because nobody expected it.

#### Beyond the totals

Check that each server's two supplies are plugged into different PDUs, not two outlets of the same one. Single-corded equipment (some switches, appliances) needs an automatic or static transfer switch, or it simply dies with its feed. The supplies must also be redundant at that load: some configurations, especially dense GPU servers with several supplies, need a minimum number working and shed performance or shut off below it. Upstream, two PDUs fed from the same UPS or panel are not two feeds.

#### Keeping it true

Capacity drifts with every change. Run the check automatically from live PDU readings, evaluate it per phase as well as per rack, and put the same rule in the approval step for new hardware. Where operations permit, prove it with a planned one-feed test.""",
        diagram="""normal:   PDU A 6.3 kW            PDU B 6.1 kW      (rating 11 kW each)
                    \\                    /
                     servers: PSU1 -> A, PSU2 -> B

A fails:  PDU A 0 kW               PDU B 12.4 kW  -> breaker trips -> rack dark

rule:     load_A + load_B <= usable rating of one feed""",
        example="""r01 needs 8.3 kW after a failure and r02 needs 12.4 kW, r03 11.1 kW, against 11 kW. r02 must shed at least 1.4 kW and r03 at least 100 W. r01 has 2.7 kW of failover room. Moving two 700 W servers from r02 to r01 gives r02 11.0 kW, exactly at the limit with no margin; moving three gives r02 10.3 kW and r01 10.4 kW. Three is the better answer, and r03 still needs its own fix, such as a power cap, since r01 is now nearly full.

Illustrative output (not captured from a live system):

```bash
$ awk -F, 'NR>1 {s=$2+$3; print $1, s, (s<=$4 ? "OK" : "AT RISK by " s-$4 " W")}' /srv/dc/feeds.csv
r01 8300 OK
r02 12400 AT RISK by 1400 W
r03 11100 AT RISK by 100 W
$ ipmitool sdr type "Power Supply"
PS1 Status       | C8h | ok  | 10.1 | Presence detected
PS2 Status       | C9h | ok  | 10.2 | Presence detected
```

Both supplies being present does not prove they use different PDUs. That needs the cabling record or a test with one feed switched off.""",
        commands="""awk -F, 'NR>1 {print $1, $2+$3}' feeds.csv       # load one feed must carry after a failure
ipmitool sdr type "Power Supply"                  # both supplies healthy before any feed work
ipmitool sel elist | grep -i 'power supply'       # past input losses that redundancy hid
ipmitool dcmi power reading                       # measured draw per server for moving decisions
snmpwalk -v3 -l authPriv -u monitor -a SHA -A "$AUTH" -x AES -X "$PRIV" pdu-r02a.example.com 1.3.6.1.4.1   # vendor PDU load readings""",
        failures=(
            ("Rack goes dark when one feed is taken down for maintenance", "Sum of both feed readings against one feed's rating", "Reduce or move load until one feed can carry it all"),
            ("A few servers die during a feed test although capacity is fine", "Trace their power cords to the PDUs", "Recable so each supply uses a different feed"),
            ("A network switch with one cord takes the rack offline", "Inventory single-corded devices", "Put single-corded devices behind a transfer switch or replace them with dual-supply models"),
            ("Both PDUs lose power at once", "Trace each PDU upstream to its panel and UPS", "Move one PDU to an independent upstream path"),
        ),
        real="""Facilities schedules UPS and breaker maintenance, and the infrastructure team must answer in advance which racks cannot lose that side. Good shops keep the answer live: PDU readings go into the monitoring system, an alert fires when A plus B passes the single-feed rating, and the report is attached to the maintenance change. Before the work, operators confirm redundancy on every host from BMC sensors, drain the riskiest Kubernetes nodes or hypervisors, and have the vendor on standby. Placement matters as much as power: replicas of one database, or control plane nodes, should not share a rack, so that a rack failure is an incident and not an outage. Ansible or the DCIM can cross-check that rule against inventory.""",
        quiz=(
            ("Feeds carry 6.3 kW and 6.1 kW with 11 kW rating each. What happens if one fails?", "The survivor must carry 12.4 kW and is likely to trip", ("Nothing, each feed was under 11 kW", "Half the servers stop and the rest continue", "The UPS absorbs the extra load indefinitely"), "Failover load is the sum of both."),
            ("What per-feed load keeps a redundant pair safe?", "Under half of one feed's usable rating on each", ("Under the full usable rating on each", "Exactly the breaker rating on one feed", "Any load if both feeds have a UPS"), "Two halves fit on one feed."),
            ("A server has two healthy supplies plugged into one PDU. What is the risk?", "Losing that PDU stops the server despite redundant supplies", ("The supplies will fight and overload", "The BMC will disable one supply", "No risk, the supplies are redundant"), "Redundancy needs independent sources."),
        ),
    ),
}
