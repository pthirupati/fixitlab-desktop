"""Lab text for the facility data-centre labs: rack power, cooling, utility/generator, containment and leaks.

All wording here is original. Hints are progressive: tier 1 says where to look, tier 5 is one step short of the answer.
Task lists come from apps/vmware_sim/datacenter_labs_facility.py via datacenter_lab_authoring.py.
"""

_TAGS = ["fix", "hands-on", "datacenter", "facility", "physical"]
_ENV = ("FixitLab's DCIM floor console: Data Hall A with racks R01 to R08, rack PDUs on two feeds (A and B), two CRAC "
        "units, the electrical, mechanical and plant rooms, and the BMC of every server.")

SPECS = {
    "dc-fac-pdu-overload-trip": {
        "environment": _ENV,
        "title": "R05 Breaker Tripped After gpu-node-02 Was Racked",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "High",
        "summary": "Find why the R05 breaker tripped, fix the cording so it cannot trip again, close the breaker and bring both servers back.",
        "symptom": ("PDU-R05 is open. app-prod-01 (R05-U10) and the newly racked gpu-node-02 (R05-U16) are dark. The GPU node was "
                    "plugged into feed A only, like everything else in the rack, and the rack was fine until it arrived."),
        "objectives": [
            "Read the load on each R05 feed and compare it with the breaker rating",
            "Re-cord the servers so neither feed is over its limit",
            "Close the breaker only once the cause is gone, then power the servers on",
            "Leave both feeds under the continuous-load limit and every other rack untouched",
        ],
        "hints": [
            (0, "Look at the electrical room first: compare the kW figure on each R05 feed with the rating the breaker can carry."),
            (10, "A breaker opens when the load it carries exceeds its rating. Closing it again without lowering the load just repeats the trip."),
            (25, "Rack servers can be corded to feed A, feed B or both. A server on both feeds splits its draw between them."),
            (40, "Open a server's BMC panel in the drawer: the power-cord buttons set which feeds it uses. Work out which servers must move so feed A drops under 5.8 kW."),
            (60, "Re-cord gpu-node-02 (and app-prod-01 if you want headroom) to A + B, close PDU-R05, then power both servers on and check neither feed passes 4.64 kW."),
        ],
        "solution": ("Cord gpu-node-02 and app-prod-01 to A + B from the BMC panel; electrical room: close PDU-R05; BMC: Power on both "
                     "servers; confirm each feed is under 4.64 kW."),
        "fail": "A feed is still over its breaker rating, the breaker is open or has tripped again, a server is off, or a feed runs above the continuous limit.",
        "tags": _TAGS + ["pdu", "power", "breaker", "load-balancing"],
        "learn": ["Why a breaker trips and why resetting it is not a fix",
                  "Balancing server load across redundant A and B feeds",
                  "The 80% continuous-load rule for branch circuits"],
    },
    "dc-fac-crac-chilled-water-loss": {
        "environment": _ENV,
        "title": "Hall A Is Overheating: Both CRACs Are Down",
        "difficulty": "hard", "minutes": 25, "xp": 200, "priority": "Highest",
        "summary": "Trace why both CRAC units stopped, restore cooling in the right order and bring the hall and the shut-down GPU node back.",
        "symptom": ("Both CRAC units read failed with the hall running hot. gpu-node-01 (R03-U08) shut itself down on inlet over-temperature. "
                    "The plant room shows chiller CH-1 tripped and CH-2 on standby."),
        "objectives": [
            "Work out what the CRAC units depend on before touching them",
            "Restore chilled water, then restore each CRAC unit",
            "Confirm the cooling capacity covers the heat load and the cold aisle is back in range",
            "Bring the shut-down GPU node back only after the hall is cool",
        ],
        "hints": [
            (0, "A CRAC unit moves heat into a water loop. Ask what supplies that loop before restoring the units."),
            (10, "The chillers live in the Chillers / Towers room. One is tripped and one is waiting on standby."),
            (25, "Start a chiller first. Restoring the CRACs with no chilled water leaves the hall with nothing to reject the heat into."),
            (40, "Then restore CRAC-1 and CRAC-2 from the mechanical room and compare the capacity of the running units with the IT load."),
            (60, "Once both CRACs run and the hall reads within range, open gpu-node-01's BMC panel and issue Power on."),
        ],
        "solution": "Chillers room: Start CH-2. Mechanical room: restore CRAC-1 and CRAC-2. gpu-node-01 BMC: Power on.",
        "fail": "No chiller is running, a CRAC is not running, the hall is still outside its range, or the GPU node is still off.",
        "tags": _TAGS + ["cooling", "crac", "chiller", "thermal"],
        "learn": ["The dependency chain from chillers to CRAC units to the cold aisle",
                  "Checking cooling capacity against the IT heat load",
                  "Restoring cooling before powering heat-producing equipment"],
    },
    "dc-fac-single-corded-feed-loss": {
        "environment": _ENV,
        "title": "db-prod-01 Went Down When One Power Feed Tripped",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "High",
        "summary": "Restore db-prod-01 after a feed A trip, then re-cord it so no single feed can take it down again.",
        "symptom": ("Feed A to rack R02 tripped overnight. db-prod-01 (R02-U10) went down with it even though R02 has a feed B. "
                    "The server shows a single power cord on feed A."),
        "objectives": [
            "Close the tripped feed A breaker and bring the database server back",
            "Find out why feed B did not carry the server",
            "Cord the server to both feeds",
            "Show that losing either feed leaves the server running",
        ],
        "hints": [
            (0, "Look at how the server is corded: the BMC panel shows which power feeds it draws from."),
            (10, "A rack has two feeds for a reason, but a server only benefits if it has a cord on each."),
            (25, "Restore feed A and power the server on first so the service is back, then deal with the cause."),
            (40, "In the server's BMC panel, the cord buttons set A only, B only or A + B. Pick the one that gives it two live paths."),
            (60, "Set A + B. The check then removes feed A and feed B in turn from a copy of the rack and expects the server to stay on."),
        ],
        "solution": "Electrical room: close PDU-R02. db-prod-01 BMC: Power on, then Cord A + B (dual).",
        "fail": "Feed A is open, the server is off, it is not corded to both feeds, or it would go down if one feed were lost.",
        "tags": _TAGS + ["pdu", "redundancy", "dual-corded", "power"],
        "learn": ["Why A/B feeds only protect dual-corded equipment",
                  "Verifying redundancy by simulating a feed loss rather than trusting a label",
                  "Fixing the cause of an outage after restoring service"],
    },
    "dc-fac-hotspot-containment-gaps": {
        "environment": _ENV,
        "title": "Hot Spot at the GPU Rack: Open Containment and Missing Blanking Panels",
        "difficulty": "medium", "minutes": 20, "xp": 150, "priority": "Medium",
        "summary": "Seal every air leak around rack R03: the open cold-aisle doors, the curtain gap and the empty rack units.",
        "symptom": ("The hot-aisle sensor is in alarm around rack R03. The cold-aisle containment doors read OPEN, the curtains read GAP, "
                    "and rack R03 has open units between its servers. The compliance figure on the panel says 61%."),
        "objectives": [
            "Find every path where hot exhaust can reach the server inlets",
            "Close the containment doors and repair the curtain gap",
            "Fit a blanking panel in each open rack unit of R03",
            "Confirm the hot-aisle alarm clears",
        ],
        "hints": [
            (0, "Hot spots in a contained aisle come from air taking a short cut. List every place air could do that around R03."),
            (10, "Containment has doors and curtains, and a rack has unused units. Each is a short cut that raises server inlet temperature."),
            (25, "The Mechanical room's Containment panel shows door and curtain state for each aisle."),
            (40, "Rack R03's physics panel in the data hall lists the open units. Each needs its own blanking panel."),
            (60, "Close the CA-A doors, fix the CA-A curtains, fit panels at U11, U17 and U22, then give the NOC monitoring a scrape to clear the alarm."),
        ],
        "solution": "Containment panel: toggle CA-A doors closed and curtains OK. R03 panel: install blanking U11, U17 and U22. NOC: wait for the next scrape.",
        "fail": "A containment door is open, a curtain has a gap, R03 still has an open unit, or the hot-aisle sensor is still in alarm.",
        "tags": _TAGS + ["containment", "airflow", "blanking-panels", "thermal"],
        "learn": ["How containment, curtains and blanking panels keep hot and cold air apart",
                  "Why a compliance percentage is not evidence that the gaps are closed",
                  "Reading a hot-aisle alarm back to its physical cause"],
    },
    "dc-fac-utility-loss-generator-ride": {
        "environment": _ENV,
        "title": "Utility Power Lost: Ride the Outage on the Generator",
        "difficulty": "hard", "minutes": 25, "xp": 200, "priority": "Highest",
        "summary": "Carry the site through a long utility outage on the generator, return to utility cleanly and sign off the DR runbook.",
        "symptom": ("The utility feed is offline and the ATS is transferring. Both UPS units are on battery with about nine minutes of "
                    "runtime. The grid operator estimates four hours to restore."),
        "objectives": [
            "Read the power chain: utility, ATS, generator, UPS",
            "Start the generator while there is still battery left",
            "Keep every server running through the transfers",
            "Retransfer to utility, stand the generator down and sign off the runbook",
        ],
        "hints": [
            (0, "Open the electrical room and read the chain from utility to UPS: what is feeding the load right now, and for how long?"),
            (10, "Batteries bridge the gap while something else takes over. Nine minutes cannot cover a four-hour outage."),
            (25, "The DR / Failover panel has the generator controls. Watch the ATS and the UPS state change after you use them."),
            (40, "When the utility returns, it should be the ATS that moves back, with the generator going to standby, not the other way round."),
            (60, "Start the generator, later restore the utility, then mark the first five runbook steps done. Skip the optional site failover."),
        ],
        "solution": "Electrical room, DR panel: Start generator; Restore utility; then complete the first five runbook steps.",
        "fail": "The generator was not started during the outage, a server dropped, the site is not back on utility, or runbook steps are unsigned.",
        "tags": _TAGS + ["ups", "generator", "ats", "power-failover"],
        "learn": ["The order of events in a utility loss: UPS, generator, ATS",
                  "Why battery runtime is a bridge and not a plan",
                  "Returning to utility and closing out a DR runbook"],
    },
    "dc-fac-underfloor-leak-response": {
        "environment": _ENV,
        "title": "Water Detected Under the Floor at the CDU Row",
        "difficulty": "hard", "minutes": 25, "xp": 200, "priority": "Highest",
        "summary": "Contain an underfloor leak by isolating the leaking CDU without letting the GPU rack lose cooling, then close out the alarms.",
        "symptom": ("The underfloor leak sensor by the CDU row is wet and the liquid loop reports an alarm. CDU-1 is pumping 42 kW of "
                    "load for the GPU rack; CDU-2 is on standby."),
        "objectives": [
            "Identify the source feeding the leaking loop",
            "Bring the standby CDU online before isolating the leaking one",
            "Stop the leaking CDU and keep the GPU node running",
            "Acknowledge the sensors and clear the loop alarm once the source is isolated",
        ],
        "hints": [
            (0, "Water under the floor by the CDU row points at the liquid loop. Read the liquid cooling panel in the mechanical room."),
            (10, "Silencing the alarm leaves the water flowing. The pump that feeds the leaking loop has to stop."),
            (25, "Stopping CDU-1 leaves the GPU rack with no liquid cooling unless the standby unit is already running."),
            (40, "Start CDU-2 first, then stop CDU-1. Only after that do the sensors and the loop flag mean anything."),
            (60, "Mechanical room: start CDU-2, stop CDU-1, clear the leak flag. NOC environmental panel: clear the leak sensors."),
        ],
        "solution": "Liquid panel: Start CDU-2, Stop CDU-1, Clear leak. NOC environmental panel: Clear leaks.",
        "fail": "CDU-1 is still running, the GPU rack lost cooling, a leak sensor is still wet, or the loop is still in alarm.",
        "tags": _TAGS + ["leak", "liquid-cooling", "cdu", "safety"],
        "learn": ["Isolating the source of a leak before acknowledging alarms",
                  "Keeping critical load cooled by failing over before shutting a unit down",
                  "Why clearing an alarm is not the same as fixing its cause"],
    },
}
