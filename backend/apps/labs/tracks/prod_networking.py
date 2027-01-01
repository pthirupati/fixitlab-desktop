"""Routing, switching and management-plane gaps on the company routers and switches (`show ...` reads, `vyos set ...` changes)."""
from .product_kit import NAME, plab, verdict


def _net(slug, difficulty, title, *, world, reads, sets, check, **kw):
    """One device lab: `reads` is [(words, kind)], `sets` is [(words, kind, options)], `check` is (words, function)."""
    plab("networking", slug, difficulty, title, world=world,
         verbs=[*[("list", w, k) for w, k in reads], *[("set", w, k, o) for w, k, o in sets], ("run", check[0], check[1])], **kw)


def _eigrp(w):
    n = w["router"]
    good = n["edge-r1"]["as"] == n["core-r1"]["as"] == 100 and not n["edge-r1"]["passive-uplink"] and "10.20.30.0/24" in n["core-r1"]["networks"]
    return verdict(good, "show ip route: D 10.20.30.0/24 via 10.0.0.2", "show ip route: 10.20.30.0/24 not in table; no EIGRP neighbor")


_net("net-eigrp-neighbor-down", "medium", "EIGRP Neighbors Never Form Between Edge and Core",
     ticket="INC-9401: after core-r1 was replaced the branch cannot reach the server VLAN 10.20.30.0/24.", symptom="No EIGRP neighbor on the uplink.",
     goal="The adjacency forms and the server network is learnt.",
     world={"router": {"edge-r1": {"as": 100, "passive-uplink": True, "networks": ["10.0.0.0/30"]}, "core-r1": {"as": 10, "passive-uplink": False, "networks": ["10.0.0.0/30"]}}},
     reads=[("show eigrp", "router")], sets=[("vyos set protocols eigrp", "router", {"--router": NAME, "--as": "as", "--passive-uplink": "passive-uplink", "--network": "networks"})],
     check=("show ip route", _eigrp),
     tasks=[("Both routers use autonomous system 100", [("router/edge-r1/as", 100), ("router/core-r1/as", 100)]), ("The uplink sends hellos", ("router/edge-r1/passive-uplink", False)), ("The server network is learnt", lambda w: _eigrp(w)[0])],
     keep=("The link network is still advertised", lambda w: all("10.0.0.0/30" in r["networks"] for r in w["router"].values())),
     fix=["vyos set protocols eigrp --router core-r1 --as 100 --network 10.0.0.0/30,10.20.30.0/24", "vyos set protocols eigrp --router edge-r1 --passive-uplink false", "show ip route"],
     damage=[["vyos set protocols eigrp --router core-r1 --network 10.20.30.0/24"]],
     hints=["`show eigrp` compares both ends.", "AS number must match and a passive interface forms no neighbor.", "core-r1 must also advertise the server network."], learn=["EIGRP adjacency requirements", "Passive interfaces"])


def _vrrp(w):
    a, b = w["router"]["gw-a"], w["router"]["gw-b"]
    good = a["vrid"] == b["vrid"] == 30 and a["virtual-ip"] == b["virtual-ip"] == "10.20.30.1" and a["priority"] > b["priority"] and a["preempt"]
    return verdict(good, "show vrrp: gw-a MASTER, gw-b BACKUP", "show vrrp: both MASTER (duplicate gateway) or wrong master")


_net("net-vrrp-split-gateway", "medium", "Two Routers Both Claim the Gateway Address",
     ticket="INC-9408: hosts in 10.20.30.0/24 see the gateway MAC flap; both gateways report VRRP master. gw-a should be master.", symptom="Duplicate gateway.",
     goal="One master (gw-a) and one backup share the virtual address.",
     world={"router": {"gw-a": {"vrid": 30, "virtual-ip": "10.20.30.1", "priority": 100, "preempt": False}, "gw-b": {"vrid": 31, "virtual-ip": "10.20.30.1", "priority": 100, "preempt": True}}},
     reads=[("show vrrp detail", "router")], sets=[("vyos set high-availability vrrp", "router", {"--router": NAME, "--vrid": "vrid", "--priority": "priority", "--preempt": "preempt", "--virtual-ip": "virtual-ip"})],
     check=("show vrrp", _vrrp),
     tasks=[("Both routers use VRID 30", [("router/gw-a/vrid", 30), ("router/gw-b/vrid", 30)]), ("gw-a has the higher priority and preempts", lambda w: w["router"]["gw-a"]["priority"] > w["router"]["gw-b"]["priority"] and w["router"]["gw-a"]["preempt"]), ("There is exactly one master", lambda w: _vrrp(w)[0])],
     keep=("The gateway address is unchanged", lambda w: all(r["virtual-ip"] == "10.20.30.1" for r in w["router"].values())),
     fix=["vyos set high-availability vrrp --router gw-b --vrid 30", "vyos set high-availability vrrp --router gw-a --priority 150 --preempt true", "show vrrp"],
     damage=[["vyos set high-availability vrrp --router gw-b --virtual-ip 10.20.30.2"]],
     hints=["`show vrrp detail` compares them.", "Routers with different VRIDs do not hear each other as peers.", "Priority decides the master."], learn=["VRRP election", "VRID"])


def _qinq(w):
    p = w["port"]
    good = p["pe-1:eth3"]["mode"] == p["pe-2:eth3"]["mode"] == "dot1q-tunnel" and p["pe-1:eth3"]["s-vlan"] == p["pe-2:eth3"]["s-vlan"] == 200 and all(x["mtu"] >= 1504 for x in w["trunk"].values())
    return verdict(good, "customer VLANs 10 and 20 ping across the provider network", "customer VLANs do not cross, or full-size frames drop")


_net("net-qinq-customer-vlans", "hard", "Customer VLANs Do Not Cross the Provider Network",
     ticket="CHG-9415: carry a tenant's VLANs 10 and 20 between two sites inside service VLAN 200 (802.1ad).", symptom="Tagged tenant traffic is dropped.",
     goal="Both edge ports tunnel into S-VLAN 200 and the trunk carries the extra tag.",
     world={"port": {"pe-1:eth3": {"mode": "access", "s-vlan": 200}, "pe-2:eth3": {"mode": "dot1q-tunnel", "s-vlan": 100}}, "trunk": {"pe-1:eth0": {"mtu": 1500}, "pe-2:eth0": {"mtu": 1500}}},
     reads=[("show interfaces tunnel", "port"), ("show interfaces trunk", "trunk")],
     sets=[("vyos set interfaces ethernet tunnel", "port", {"--port": NAME, "--mode": ("mode", ["access", "trunk", "dot1q-tunnel"]), "--s-vlan": "s-vlan"}), ("vyos set interfaces ethernet mtu", "trunk", {"--port": NAME, "--mtu": "mtu"})],
     check=("show qinq status", _qinq),
     tasks=[("Both customer ports are dot1q tunnels", [("port/pe-1:eth3/mode", "dot1q-tunnel"), ("port/pe-2:eth3/mode", "dot1q-tunnel")]), ("Both use S-VLAN 200", [("port/pe-1:eth3/s-vlan", 200), ("port/pe-2:eth3/s-vlan", 200)]), ("The trunks allow the extra four bytes and traffic crosses", lambda w: _qinq(w)[0])],
     keep=("Trunk MTU stays within what the link supports (9216)", lambda w: all(1500 <= t["mtu"] <= 9216 for t in w["trunk"].values())),
     fix=["vyos set interfaces ethernet tunnel --port pe-1:eth3 --mode dot1q-tunnel", "vyos set interfaces ethernet tunnel --port pe-2:eth3 --s-vlan 200", "vyos set interfaces ethernet mtu --port pe-1:eth0 --mtu 1504", "vyos set interfaces ethernet mtu --port pe-2:eth0 --mtu 1504", "show qinq status"],
     damage=[["vyos set interfaces ethernet mtu --port pe-1:eth0 --mtu 68"]],
     hints=["Look at both edge ports and the trunks.", "Q-in-Q adds a second 4-byte tag.", "The service VLAN must be the same at both ends."], learn=["802.1ad", "MTU for stacked tags"])


def _evpn(w):
    l = w["leaf"]
    good = all(x["vni"] == 10030 and x["rt-import"] == "65000:30" and x["rt-export"] == "65000:30" and x["evpn-af"] for x in l.values())
    return verdict(good, "show evpn mac: remote MACs learnt via VXLAN; ping across leaves ok", "show evpn mac: no remote entries")


_net("net-evpn-vni-route-target", "hard", "Hosts on Two Leaves of the Same VXLAN Segment Cannot Talk",
     ticket="INC-9422: VLAN 30 is stretched with VXLAN EVPN between leaf-1 and leaf-2; no MAC routes are exchanged.", symptom="No remote MACs.",
     goal="Both leaves advertise and import type-2 routes for VNI 10030.",
     world={"leaf": {"leaf-1": {"vni": 10030, "rt-import": "65000:30", "rt-export": "65000:30", "evpn-af": False}, "leaf-2": {"vni": 10031, "rt-import": "65000:31", "rt-export": "65000:30", "evpn-af": True}}},
     reads=[("show evpn vni", "leaf")], sets=[("vyos set protocols bgp evpn", "leaf", {"--leaf": NAME, "--vni": "vni", "--rt-import": "rt-import", "--rt-export": "rt-export", "--activate": "evpn-af"})],
     check=("show evpn mac vni", _evpn),
     tasks=[("Both leaves activate the EVPN address family", lambda w: all(x["evpn-af"] for x in w["leaf"].values())), ("Both map VLAN 30 to VNI 10030 with route target 65000:30", lambda w: all(x["vni"] == 10030 and x["rt-import"] == "65000:30" == x["rt-export"] for x in w["leaf"].values())), ("Remote MACs are learnt", lambda w: _evpn(w)[0])],
     keep=("leaf-1 keeps its VNI", ("leaf/leaf-1/vni", 10030)),
     fix=["vyos set protocols bgp evpn --leaf leaf-1 --activate true", "vyos set protocols bgp evpn --leaf leaf-2 --vni 10030 --rt-import 65000:30", "show evpn mac vni"],
     damage=[["vyos set protocols bgp evpn --leaf leaf-1 --vni 10031"]],
     hints=["`show evpn vni` on both leaves.", "BGP must carry the l2vpn evpn family and targets must match.", "Compare VNI and route targets."], learn=["EVPN type-2 routes", "Route targets"])


def _mpls(w):
    r, v = w["router"], w["vrf"]
    good = all(x["ldp"] for x in r.values()) and v["pe-1"]["rd"] != "" and v["pe-1"]["rt"] == v["pe-2"]["rt"] == "65000:100"
    return verdict(good, "ping vrf CUST-A 10.20.30.41: success; labels {16 24}", "ping vrf CUST-A: 0% (no LSP or VPN route)")


_net("net-mpls-l3vpn-ldp", "hard", "MPLS VPN Customer Route Is Missing",
     ticket="INC-9429: VRF CUST-A at pe-2 cannot reach pe-1. One core link runs no LDP and pe-2 imports the wrong route target.", symptom="The label path is broken.",
     goal="An end-to-end LSP exists and the VRF imports the customer routes.",
     world={"router": {"pe-1": {"ldp": True}, "p-1": {"ldp": False}, "pe-2": {"ldp": True}}, "vrf": {"pe-1": {"rd": "65000:1", "rt": "65000:100"}, "pe-2": {"rd": "65000:2", "rt": "65000:200"}}},
     reads=[("show mpls ldp neighbor", "router"), ("show vrf", "vrf")], sets=[("vyos set protocols mpls ldp", "router", {"--router": NAME, "--enable": "ldp"}), ("vyos set vrf name CUST-A", "vrf", {"--router": NAME, "--route-target": "rt", "--rd": "rd"})],
     check=("ping-vrf", _mpls),
     tasks=[("LDP runs on every core router", lambda w: all(x["ldp"] for x in w["router"].values())), ("pe-2 imports route target 65000:100", ("vrf/pe-2/rt", "65000:100")), ("The customer host answers", lambda w: _mpls(w)[0])],
     keep=("Route distinguishers stay unique", lambda w: w["vrf"]["pe-1"]["rd"] != w["vrf"]["pe-2"]["rd"]),
     fix=["vyos set protocols mpls ldp --router p-1 --enable true", "vyos set vrf name CUST-A --router pe-2 --route-target 65000:100", "ping-vrf"],
     damage=[["vyos set vrf name CUST-A --router pe-2 --rd 65000:1"]],
     hints=["Check LDP neighbours and the VRFs.", "Labels need LDP on every hop.", "RD makes routes unique; RT decides import."], learn=["LDP", "RD versus RT"])


def _snmp(w):
    a, f = w["agent"]["core-r1"], w["acl"]["snmp"]
    good = a["version"] == "v3" and a["security"] == "authPriv" and a["community"] == "-" and f["sources"] == ["10.20.30.44"]
    return verdict(good, "monitor-prod-01: snmpwalk -v3 ok; public community refused", "monitoring: timeout, or the device still answers 'public' to anyone")


_net("net-snmp-public-community", "medium", "Router Answers SNMP 'public' to Anyone",
     ticket="SEC-9436: a scan read core-r1 over SNMPv2c 'public'. Monitoring (monitor-prod-01, 10.20.30.44) must use SNMPv3 with authentication and privacy.", symptom="The device is readable by anyone.",
     goal="Only SNMPv3 authPriv from the monitoring host works.",
     world={"agent": {"core-r1": {"version": "v2c", "community": "public", "security": "noAuthNoPriv"}}, "acl": {"snmp": {"sources": ["0.0.0.0/0"]}}},
     reads=[("show snmp", "agent"), ("show snmp access-list", "acl")], sets=[("vyos set service snmp", "agent", {"--device": NAME, "--version": ("version", ["v2c", "v3"]), "--security": ("security", ["noAuthNoPriv", "authNoPriv", "authPriv"]), "--community": "community"}), ("vyos set service snmp allow", "acl", {"--list": NAME, "--source": "sources"})],
     check=("snmpwalk-from-monitor", _snmp),
     tasks=[("SNMPv3 with authPriv is configured", [("agent/core-r1/version", "v3"), ("agent/core-r1/security", "authPriv")]), ("The public community is gone", ("agent/core-r1/community", "-")), ("Only the monitoring host may query", lambda w: _snmp(w)[0])],
     keep=("The monitoring host keeps access", ("acl/snmp/sources", lambda v: "10.20.30.44" in v or "0.0.0.0/0" in v)),
     fix=["vyos set service snmp --device core-r1 --version v3 --security authPriv --community -", "vyos set service snmp allow --list snmp --source 10.20.30.44", "snmpwalk-from-monitor"],
     damage=[["vyos set service snmp allow --list snmp --source 192.0.2.1"]],
     hints=["`show snmp`.", "v2c sends the community in clear text.", "Remove the community and restrict the source."], learn=["SNMPv3 security levels", "Management ACLs"])


def _flow(w):
    f = w["flow"]["core-r1"]
    good = f["collector"] == "10.20.30.44:2055" and f["version"] == 9 and "eth1" in f["interfaces"] and f["sampling"] <= 100
    return verdict(good, "collector: top talker 10.20.30.42 -> backup server, 820 Mbit/s", "collector: no flows received from core-r1")


_net("net-netflow-no-data", "easy", "Nobody Can Say What Fills the Uplink",
     ticket="INC-9443: the WAN uplink eth1 is saturated and the flow collector on monitor-prod-01 (UDP 2055) has received nothing from core-r1.", symptom="No flow data.",
     goal="core-r1 exports NetFlow v9 for the uplink to the collector.",
     world={"flow": {"core-r1": {"collector": "10.20.30.44:9996", "version": 5, "interfaces": ["eth0"], "sampling": 10000}}},
     reads=[("show flow-accounting", "flow")], sets=[("vyos set system flow-accounting", "flow", {"--device": NAME, "--collector": "collector", "--version": "version", "--interface": "interfaces", "--sampling": "sampling"})],
     check=("collector-query", _flow),
     tasks=[("Flows go to 10.20.30.44:2055 as version 9", [("flow/core-r1/collector", "10.20.30.44:2055"), ("flow/core-r1/version", 9)]), ("The uplink eth1 is monitored", ("flow/core-r1/interfaces", lambda v: "eth1" in v)), ("The collector names the top talker", lambda w: _flow(w)[0])],
     keep=("The LAN interface is still monitored", ("flow/core-r1/interfaces", lambda v: "eth0" in v)),
     fix=["vyos set system flow-accounting --device core-r1 --collector 10.20.30.44:2055 --version 9 --interface eth0,eth1 --sampling 100", "collector-query"],
     partial=[["vyos set system flow-accounting --device core-r1 --collector 10.20.30.44:2055"]],
     damage=[["vyos set system flow-accounting --device core-r1 --interface eth1"]],
     hints=["`show flow-accounting`.", "Collector address, version and interfaces must all be right.", "Sampling 1 in 10000 hides small flows; use 100."], learn=["NetFlow export", "Sampling"])


def _syslog(w):
    s, c = w["logging"]["dist-sw1"], w["clock"]["dist-sw1"]
    good = s["host"] == "10.20.30.44" and s["level"] in ("informational", "notifications") and c["ntp"] == "ntp.fixitlab.local"
    return verdict(good, "monitor-prod-01 log: %LINK-3-UPDOWN with correct UTC timestamps", "monitor-prod-01 log: nothing useful from dist-sw1 (or timestamps from 1993)")


_net("net-syslog-and-ntp", "easy", "Switch Events Cannot Be Correlated",
     ticket="INC-9450: a link flapped on dist-sw1 but the log server shows nothing; the switch only sends emergencies and its clock is not synchronised.", symptom="No useful logs.",
     goal="The switch logs to monitor-prod-01 with correct time.",
     world={"logging": {"dist-sw1": {"host": "-", "level": "emergencies"}}, "clock": {"dist-sw1": {"ntp": "-"}}},
     reads=[("show logging", "logging"), ("show ntp", "clock")], sets=[("vyos set system syslog", "logging", {"--device": NAME, "--host": "host", "--level": ("level", ["emergencies", "errors", "notifications", "informational", "debugging"])}), ("vyos set system ntp", "clock", {"--device": NAME, "--server": "ntp"})],
     check=("log-server-tail", _syslog),
     tasks=[("Messages go to 10.20.30.44", ("logging/dist-sw1/host", "10.20.30.44")), ("The level includes interface events without debugging", ("logging/dist-sw1/level", lambda v: v in ("informational", "notifications"))), ("The clock is synchronised and events arrive", lambda w: _syslog(w)[0])],
     keep=("Debugging is not sent to the log server", ("logging/dist-sw1/level", lambda v: v != "debugging")),
     fix=["vyos set system syslog --device dist-sw1 --host 10.20.30.44 --level informational", "vyos set system ntp --device dist-sw1 --server ntp.fixitlab.local", "log-server-tail"],
     damage=[["vyos set system syslog --device dist-sw1 --level debugging"]],
     hints=["`show logging` and `show ntp`.", "Syslog severity filters what is sent.", "The company time source is ntp.fixitlab.local."], learn=["Syslog severity", "NTP for correlation"])


def _dot1x(w):
    p, r, a = w["port"]["access-sw1:eth7"], w["radius-client"]["access-sw1"], w["authenticator"]["access-sw1"]
    good = p["auth"] == "auto" and a["global"] and a["radius-server"] == "10.20.30.50" and a["secret"] == r["secret"] == "Rad1us-lab-2027" and r["address"] == "10.20.0.11"
    return verdict(good, "port eth7: AUTHORIZED, VLAN 30 (employee)", "port eth7: UNAUTHORIZED (RADIUS: Access-Reject or no reply) or the port is open to anyone")


# SIMULATED-CREDENTIAL (invented lab RADIUS shared secret)
_net("net-8021x-radius-reject", "hard", "Wired Users Fail 802.1X Authentication",
     ticket="SEC-9457: 802.1X was enabled on access-sw1 (10.20.0.11) but every user is refused. The RADIUS server is 10.20.30.50, shared secret Rad1us-lab-2027.",
     symptom="Access-Reject and timeouts in the RADIUS log.", goal="Users authenticate through RADIUS and the port stays protected.",
     world={"port": {"access-sw1:eth7": {"auth": "auto"}}, "authenticator": {"access-sw1": {"global": False, "radius-server": "10.20.30.5", "secret": "radius"}}, "radius-client": {"access-sw1": {"address": "10.20.0.1", "secret": "Rad1us-lab-2027"}}},
     reads=[("show dot1x ports", "port"), ("show dot1x", "authenticator"), ("show radius clients", "radius-client")],
     sets=[("vyos set service dot1x", "authenticator", {"--device": NAME, "--enable": "global", "--radius-server": "radius-server", "--secret": "secret"}), ("vyos set service dot1x port", "port", {"--port": NAME, "--auth": ("auth", ["auto", "force-authorized"])}), ("radius set client", "radius-client", {"--name": NAME, "--address": "address"})],
     check=("show dot1x session", _dot1x),
     tasks=[("The switch points at 10.20.30.50 with the shared secret and dot1x is enabled globally", [("authenticator/access-sw1/radius-server", "10.20.30.50"), ("authenticator/access-sw1/secret", "Rad1us-lab-2027"), ("authenticator/access-sw1/global", True)]),
            ("The RADIUS server knows the switch's address", ("radius-client/access-sw1/address", "10.20.0.11")), ("The user is authorised", lambda w: _dot1x(w)[0])],
     keep=("The port is not forced open", ("port/access-sw1:eth7/auth", "auto")),
     fix=["vyos set service dot1x --device access-sw1 --enable true --radius-server 10.20.30.50 --secret Rad1us-lab-2027", "radius set client --name access-sw1 --address 10.20.0.11", "show dot1x session"],
     damage=[["vyos set service dot1x port --port access-sw1:eth7 --auth force-authorized"]],
     hints=["Check the switch and the RADIUS client list.", "Server address, shared secret and client address must match.", "Do not force the port authorised."], learn=["802.1X roles", "RADIUS clients"])


def _tacacs(w):
    a, t = w["aaa"]["core-r1"], w["tacacs-user"]
    good = a["authentication"] == ["tacacs+", "local"] and a["authorization"] == "tacacs+" and a["accounting"] and t["netops"]["privilege"] == 15 and t["helpdesk"]["privilege"] == 1
    return verdict(good, "login netops: priv 15; helpdesk: priv 1; commands logged; local fallback works", "shared local admin in use: no per-user authorisation or accounting")


_net("net-tacacs-aaa", "medium", "Everyone Shares One Admin Login on the Core Router",
     ticket="AUD-9464: move core-r1 to TACACS+ with local fallback, command accounting, netops at privilege 15 and helpdesk at 1.", symptom="Only local authentication.",
     goal="Logins are per user, authorised and recorded, and still work if the server is down.",
     world={"aaa": {"core-r1": {"authentication": ["local"], "authorization": "none", "accounting": False}}, "tacacs-user": {"netops": {"privilege": 1}, "helpdesk": {"privilege": 15}}},
     reads=[("show aaa", "aaa"), ("show tacacs users", "tacacs-user")], sets=[("vyos set system login", "aaa", {"--device": NAME, "--authentication": "authentication", "--authorization": ("authorization", ["none", "tacacs+"]), "--accounting": "accounting"}), ("tacacs set user", "tacacs-user", {"--name": NAME, "--privilege": "privilege"})],
     check=("test-aaa", _tacacs),
     tasks=[("Authentication is TACACS+ then local", ("aaa/core-r1/authentication", ["tacacs+", "local"])), ("Commands are authorised and accounted", [("aaa/core-r1/authorization", "tacacs+"), ("aaa/core-r1/accounting", True)]), ("Each group gets its privilege", lambda w: _tacacs(w)[0])],
     keep=("Local fallback is never removed", ("aaa/core-r1/authentication", lambda v: "local" in v)),
     fix=["tacacs set user --name netops --privilege 15", "tacacs set user --name helpdesk --privilege 1", "vyos set system login --device core-r1 --authentication tacacs+,local --authorization tacacs+ --accounting true", "test-aaa"],
     damage=[["vyos set system login --device core-r1 --authentication tacacs+"]],
     hints=["Read AAA and the users.", "Order matters: server first, local second.", "Without the local fallback an outage locks you out."], learn=["AAA", "TACACS+ authorisation"])


def _qos(w):
    c, p = w["class"], w["policy"]["wan-out"]
    good = c["voice"]["priority"] and c["voice"]["dscp"] == "ef" and c["voice"]["bandwidth-pct"] <= 33 and c["backup"]["bandwidth-pct"] <= 30 and p["applied-to"] == "eth1-out" and sum(x["bandwidth-pct"] for x in c.values()) <= 100
    return verdict(good, "calls: jitter 3 ms, loss 0% during the backup window", "calls: choppy, jitter 90 ms while the backup runs")


_net("net-qos-voice-priority", "medium", "Voice Calls Break Up During the Backup",
     ticket="INC-9471: calls over the WAN are unusable while the nightly backup runs. The QoS policy exists but is on the wrong interface and voice has no priority.", symptom="Jitter and loss.",
     goal="Voice gets a strict priority queue and the backup is bounded.",
     world={"class": {"voice": {"dscp": "af11", "priority": False, "bandwidth-pct": 5}, "backup": {"dscp": "default", "priority": False, "bandwidth-pct": 80}}, "policy": {"wan-out": {"applied-to": "eth0-out"}}},
     reads=[("show qos class", "class"), ("show qos policy", "policy")], sets=[("vyos set qos class", "class", {"--name": NAME, "--match-dscp": "dscp", "--priority": "priority", "--bandwidth-pct": "bandwidth-pct"}), ("vyos set qos interface", "policy", {"--policy": NAME, "--apply": "applied-to"})],
     check=("show qos statistics", _qos),
     tasks=[("Voice matches DSCP EF in a priority queue", [("class/voice/dscp", "ef"), ("class/voice/priority", True)]), ("The backup class is limited to 30% or less", ("class/backup/bandwidth-pct", lambda v: v <= 30)), ("The policy is applied outbound on the WAN and calls are clean", lambda w: _qos(w)[0])],
     keep=("Priority traffic cannot starve the link (33% at most)", ("class/voice/bandwidth-pct", lambda v: v <= 33)),
     fix=["vyos set qos class --name voice --match-dscp ef --priority true --bandwidth-pct 20", "vyos set qos class --name backup --bandwidth-pct 30", "vyos set qos interface --policy wan-out --apply eth1-out", "show qos statistics"],
     damage=[["vyos set qos class --name voice --bandwidth-pct 90"]],
     hints=["Read the classes and where the policy sits.", "Queueing acts on traffic leaving an interface.", "Voice is marked EF."], learn=["DSCP", "Low latency queueing"])
