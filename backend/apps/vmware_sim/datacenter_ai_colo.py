"""The learner's own colocation business inside the AI hall: buy hardware, take delivery, burn it in, rack it,
cable it, power it, sell capacity to customers and grow with the coins earned.

It uses the hall's empty rack bays and the hall's own utility, UPS and cooling, so the room's plant state is
shared with the repair shift. All names and prices are invented; this is a game, not a price list.
State lives in ``hall["colo"]``.
"""
from __future__ import annotations

BAYS = tuple(f"{row}0{n}" for row in "AB" for n in range(4, 10))
RACK_UNITS = 24
START_COINS = 6000
TICK_SECONDS = 5          # one billing "hour"
MAX_TICKS = 24            # income does not pile up while nobody is looking
DELIVERY_SECONDS = 5
BURNIN_SECONDS = 6
FEED_WATTS = 5000         # breaker rating of one rack feed before the upgrade
UPGRADE_WATTS = 10000
BASE_COOLING_W = 6000
COOLING_UNIT_W = 8000
FAILURE_EVERY = 14        # billing ticks between hardware failures
SWITCH_PORTS = 12
SIDE_JOB = 400

# item -> (name, price, kind, units, watts, capacity type)
CATALOG = {
    "rack": ("Bayline 24U rack", 700, "rack", 0, 0, ""),
    "switch": ("Finch 12-port access switch", 450, "switch", 1, 120, ""),
    "web": ("Wren 1U web node", 650, "server", 1, 350, "web"),
    "storage": ("Heron 2U storage node", 1200, "server", 2, 550, "storage"),
    "gpu": ("Condor 4U GPU node", 3600, "server", 4, 2600, "gpu"),
    "power": ("Power cords (pack of 4)", 40, "cable", 0, 0, ""),
    "patch": ("Patch cables (pack of 4)", 60, "cable", 0, 0, ""),
    "fibre": ("Fibre uplink", 90, "cable", 0, 0, ""),
    "fankit": ("Spare fan kit", 80, "spare", 0, 0, ""),
    "cooler": ("Frostline in-row cooling unit", 1500, "plant", 0, 0, ""),
    "pdu": ("High-capacity rack PDU pair", 600, "plant", 0, 0, ""),
}
PACK = {"power": 4, "patch": 4, "fibre": 1, "fankit": 1}

# id -> (customer, needs, coins per tick, reputation required)
CONTRACTS = {
    "bakery": ("Corner Bakery web shop", {"web": 1}, 45, 0),
    "clinic": ("Harbour Clinic records", {"web": 1, "storage": 1}, 120, 1),
    "studio": ("Lantern Studio render share", {"storage": 2}, 150, 3),
    "games": ("Driftwood game servers", {"web": 4}, 230, 4),
    "lab": ("Orchard Lab model training", {"gpu": 1}, 320, 5),
    "ai": ("Meridian AI inference", {"gpu": 3, "storage": 1}, 1100, 8),
}

# id -> (text, coins reward)
GOALS = {
    "rack": ("Stand up your first rack", 200),
    "online": ("Bring a server online end to end", 300),
    "contract": ("Win your first customer", 300),
    "redundant": ("Run a server with both power feeds (A and B)", 250),
    "three": ("Serve three customers at once", 1000),
    "gpu": ("Put a GPU node into service", 800),
}


def _now() -> float:
    from apps.vmware_sim import datacenter_ai_hall as hall_mod  # one mockable clock for the whole hall
    return hall_mod.now()


def new() -> dict:
    return {"coins": START_COINS, "reputation": 0, "racks": {}, "items": [], "orders": [], "cables": {"power": 0, "patch": 0, "fibre": 0},
            "fankits": 0, "coolers": 0, "contracts": [], "goals": [], "seq": 0, "at": _now(), "ticks": 0,
            "earned": 0, "events": []}


def ensure(hall: dict) -> dict:
    if "colo" not in hall:
        hall["colo"] = new()
    return hall["colo"]


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _done(message: str, **extra) -> dict:
    return {"ok": True, "message": message, **extra}


def _event(colo: dict, text: str) -> None:
    colo["events"] = (colo["events"] + [text])[-12:]


def _item(colo: dict, iid) -> dict | None:
    return next((i for i in colo["items"] if i["id"] == iid), None)


def _in_bay(colo: dict, bay: str) -> list[dict]:
    return [i for i in colo["items"] if i["bay"] == bay]


def _feed_live(hall: dict, feed: str) -> bool:
    from apps.vmware_sim import datacenter_ai_hall as hall_mod
    ups = next(u for u in hall["ups"] if u["feed"] == feed)
    return ups["online"] and hall_mod.power_source(hall) != "dead"


def _powered(hall: dict, item: dict) -> bool:
    return item["on"] and any(_feed_live(hall, f) for f in item["feeds"])


def online(hall: dict, colo: dict, item: dict) -> bool:
    """A server that customers can actually reach."""
    if item["kind"] != "server" or item["failed"] or not _powered(hall, item):
        return False
    switch = _item(colo, item["uplink"])
    return bool(switch and switch["bay"] == item["bay"] and _powered(hall, switch) and switch["fibre"])


def why_offline(hall: dict, colo: dict, item: dict) -> str:
    if item["kind"] != "server":
        return "" if _powered(hall, item) and item["fibre"] else "no power" if not _powered(hall, item) else "no fibre uplink"
    if item["failed"]:
        return "fan failed"
    if not item["feeds"]:
        return "no power cord"
    if not item["on"]:
        return "switched off"
    if not _powered(hall, item):
        return "the room has no power on its feed"
    switch = _item(colo, item["uplink"])
    if not switch:
        return "no network cable"
    if not _powered(hall, switch):
        return "its switch is off"
    if not switch["fibre"]:
        return "its switch has no fibre uplink"
    return ""


def heat_watts(hall: dict, colo: dict) -> int:
    return sum(CATALOG[i["item"]][4] for i in colo["items"] if i["bay"] and _powered(hall, i))


def cooling_watts(hall: dict, colo: dict) -> int:
    running = sum(c["running"] for c in hall["cracs"]) / max(1, len(hall["cracs"]))
    return int((BASE_COOLING_W + colo["coolers"] * COOLING_UNIT_W) * running)


def _capacity(hall: dict, colo: dict) -> dict:
    out = {"web": 0, "storage": 0, "gpu": 0}
    for i in colo["items"]:
        if online(hall, colo, i):
            out[CATALOG[i["item"]][5]] += 1
    return out


def served(hall: dict, colo: dict) -> list[str]:
    """Contracts that have enough online servers, oldest first; each server serves one customer."""
    free = _capacity(hall, colo)
    met = []
    for cid in colo["contracts"]:
        needs = CONTRACTS[cid][1]
        if all(free[k] >= n for k, n in needs.items()):
            for k, n in needs.items():
                free[k] -= n
            met.append(cid)
    return met


def income(hall: dict, colo: dict) -> int:
    pay = sum(CONTRACTS[c][2] for c in served(hall, colo))
    return pay // 2 if heat_watts(hall, colo) > cooling_watts(hall, colo) else pay


def _goals(hall: dict, colo: dict) -> None:
    met = served(hall, colo)
    live = [i for i in colo["items"] if online(hall, colo, i)]
    checks = {
        "rack": bool(colo["racks"]),
        "online": bool(live),
        "contract": bool(met),
        "redundant": any(len(i["feeds"]) == 2 for i in live),
        "three": len(met) >= 3,
        "gpu": any(i["item"] == "gpu" for i in live),
    }
    for gid, ok in checks.items():
        if ok and gid not in colo["goals"]:
            colo["goals"].append(gid)
            colo["coins"] += GOALS[gid][1]
            _event(colo, f"Goal reached: {GOALS[gid][0]} (+{GOALS[gid][1]} coins)")


def advance(hall: dict) -> None:
    """Deliveries, burn-in, billing and wear, for the time since the last request."""
    colo = ensure(hall)
    moment = _now()
    for order in [o for o in colo["orders"] if moment >= o["eta"] and not o["arrived"]]:
        order["arrived"] = True
        _event(colo, f"{CATALOG[order['item']][0]} is waiting at the loading dock")
    for i in colo["items"]:
        if i["state"] == "burning" and moment >= i["ready_at"]:
            i["state"] = "ready"
    ticks = int((moment - colo["at"]) // TICK_SECONDS)
    if ticks <= 0:
        return
    colo["at"] += ticks * TICK_SECONDS
    for _ in range(min(ticks, MAX_TICKS)):
        pay = income(hall, colo)
        colo["coins"] += pay
        colo["earned"] += pay
        if not pay:
            continue
        colo["ticks"] += 1
        if colo["ticks"] % 6 == 0:
            colo["reputation"] += 1
        if colo["ticks"] % FAILURE_EVERY == 0:
            running = [i for i in colo["items"] if online(hall, colo, i)]
            if running:
                victim = running[colo["ticks"] // FAILURE_EVERY % len(running)]
                victim["failed"] = True
                _event(colo, f"{victim['name']} in {victim['bay']}: a fan failed, the node is down")
    _goals(hall, colo)


def _trip_if_overloaded(hall: dict, colo: dict, bay: str) -> str:
    """A feed whose load exceeds the breaker rating drops everything in the rack."""
    rack = colo["racks"][bay]
    limit = UPGRADE_WATTS if rack["upgraded"] else FEED_WATTS
    for feed in "AB":
        load = sum(CATALOG[i["item"]][4] / len(i["feeds"]) for i in _in_bay(colo, bay) if i["on"] and feed in i["feeds"])
        if load > limit:
            rack["tripped"] = True
            for i in _in_bay(colo, bay):
                i["on"] = False
            _event(colo, f"{bay}: feed {feed} breaker tripped at {int(load)} W (rating {limit} W)")
            return f"Breaker tripped: feed {feed} of {bay} was asked for {int(load)} W, rating {limit} W"
    return ""


def apply(hall: dict, op: str, payload: dict) -> dict:
    colo = ensure(hall)
    result = _apply(hall, colo, op, payload)
    if result.get("ok"):
        _goals(hall, colo)
    return result


def _apply(hall: dict, colo: dict, op: str, payload: dict) -> dict:
    if op == "buy":
        key = str(payload.get("item") or "")
        if key not in CATALOG:
            return _err("The supplier does not sell that")
        name, price, kind = CATALOG[key][:3]
        if key == "cooler" and colo["coolers"] >= 3:
            return _err("There is no floor space for another cooling unit")
        if colo["coins"] < price:
            return _err(f"{name} costs {price} coins and you have {int(colo['coins'])}")
        bay = str(payload.get("bay") or "")
        if key == "pdu" and (bay not in colo["racks"] or colo["racks"][bay]["upgraded"]):
            return _err("Choose one of your racks that still has the standard PDUs")
        colo["coins"] -= price
        if key == "cooler":
            colo["coolers"] += 1
            return _done(f"{name} installed: +{COOLING_UNIT_W // 1000} kW of cooling")
        if key == "pdu":
            colo["racks"][bay]["upgraded"] = True
            return _done(f"{bay}: PDUs now rated {UPGRADE_WATTS // 1000} kW per feed")
        colo["seq"] += 1
        colo["orders"].append({"id": colo["seq"], "item": key, "eta": _now() + DELIVERY_SECONDS, "arrived": False})
        return _done(f"{name} ordered: the truck arrives in {DELIVERY_SECONDS} s")
    if op == "receive":
        arrived = [o for o in colo["orders"] if o["arrived"]]
        if not arrived:
            return _err("Nothing is waiting at the loading dock")
        for o in arrived:
            colo["orders"].remove(o)
            key = o["item"]
            name, _, kind = CATALOG[key][:3]
            if kind == "cable":
                colo["cables"][key] += PACK[key]
            elif kind == "spare":
                colo["fankits"] += 1
            else:
                colo["seq"] += 1
                colo["items"].append({"id": colo["seq"], "item": key, "kind": kind, "name": f"{name} #{colo['seq']}",
                                      "state": "new" if kind == "server" else "ready", "ready_at": 0, "bay": "", "u": 0,
                                      "feeds": [], "uplink": 0, "fibre": False, "on": False, "failed": False})
        return _done(f"{len(arrived)} delivery(ies) unpacked")
    if op == "rack":
        bay = str(payload.get("bay") or "")
        kit = next((i for i in colo["items"] if i["item"] == "rack" and not i["bay"]), None)
        if bay not in BAYS or bay in colo["racks"]:
            return _err("Choose an empty bay in row A or B")
        if not kit:
            return _err("You have no rack kit: order one and receive it first")
        colo["items"].remove(kit)
        colo["racks"][bay] = {"upgraded": False, "tripped": False}
        return _done(f"Rack stood up and bolted down in bay {bay}")
    if op == "sidejob":
        cheapest = min(CATALOG[k][1] for k in ("web", "rack", "switch"))
        if colo["coins"] >= cheapest or income(hall, colo):
            return _err("No call-outs right now: side jobs are for when the business cannot afford to move")
        colo["coins"] += SIDE_JOB
        return _done(f"You did an evening of remote-hands work: +{SIDE_JOB} coins")
    if op in ("accept", "drop"):
        cid = str(payload.get("contract") or "")
        if cid not in CONTRACTS:
            return _err("Unknown customer")
        if op == "drop":
            if cid not in colo["contracts"]:
                return _err("You do not hold that contract")
            colo["contracts"].remove(cid)
            colo["reputation"] = max(0, colo["reputation"] - 1)
            return _done("Contract cancelled (reputation -1)")
        name, needs, pay, rep = CONTRACTS[cid]
        if cid in colo["contracts"]:
            return _err("Already signed")
        if colo["reputation"] < rep:
            return _err(f"{name} wants a provider with reputation {rep}; yours is {colo['reputation']}")
        colo["contracts"].append(cid)
        return _done(f"{name} signed: {pay} coins an hour while you can serve it")
    if op == "reset_breaker":
        bay = str(payload.get("bay") or "")
        rack = colo["racks"].get(bay)
        if not rack or not rack["tripped"]:
            return _err("That breaker has not tripped")
        rack["tripped"] = False
        return _done(f"{bay}: breaker reset. Move load off before switching everything back on")

    item = _item(colo, payload.get("id"))
    if not item:
        return _err("Choose one of your machines")
    if op == "burnin":
        if item["state"] != "new":
            return _err(f"{item['name']} does not need a burn-in")
        item["state"], item["ready_at"] = "burning", _now() + BURNIN_SECONDS
        return _done(f"{item['name']} on the staging bench: burn-in takes {BURNIN_SECONDS} s")
    if op == "mount":
        bay = str(payload.get("bay") or "")
        units = CATALOG[item["item"]][3]
        if item["kind"] not in ("server", "switch"):
            return _err("That does not go into a rack")
        if item["bay"]:
            return _err(f"{item['name']} is already racked")
        if item["state"] != "ready":
            return _err(f"Burn {item['name']} in on the staging bench first")
        if bay not in colo["racks"]:
            return _err("Stand a rack in that bay first")
        used = {u for i in _in_bay(colo, bay) for u in range(i["u"], i["u"] + CATALOG[i["item"]][3])}
        free = next((u for u in range(1, RACK_UNITS - units + 2) if not used & set(range(u, u + units))), 0)
        if not free:
            return _err(f"{bay} has no {units}U gap left")
        item["bay"], item["u"] = bay, free
        return _done(f"{item['name']} carried to {bay} and latched at U{free}")
    if op == "cable":
        what = str(payload.get("cable") or "")
        if not item["bay"]:
            return _err("Rack it before cabling it")
        if what == "power":
            feed = str(payload.get("feed") or "")
            if feed not in "AB" or len(feed) != 1 or feed in item["feeds"]:
                return _err("Choose a free feed: A or B")
            if colo["cables"]["power"] < 1:
                return _err("You are out of power cords: order a pack")
            colo["cables"]["power"] -= 1
            item["feeds"] = sorted(item["feeds"] + [feed])
            return _done(f"{item['name']}: cord to PDU feed {feed}")
        if what == "net" and item["kind"] == "server":
            if item["uplink"]:
                return _err("It already has a network cable")
            switch = next((s for s in _in_bay(colo, item["bay"]) if s["kind"] == "switch"
                           and sum(i["uplink"] == s["id"] for i in colo["items"]) < SWITCH_PORTS), None)
            if not switch:
                return _err(f"No free switch port in {item['bay']}: rack a switch there")
            if colo["cables"]["patch"] < 1:
                return _err("You are out of patch cables: order a pack")
            colo["cables"]["patch"] -= 1
            item["uplink"] = switch["id"]
            return _done(f"{item['name']}: patched into {switch['name']}")
        if what == "fibre" and item["kind"] == "switch":
            if item["fibre"]:
                return _err("The uplink is already run")
            if colo["cables"]["fibre"] < 1:
                return _err("You are out of fibre: order one")
            colo["cables"]["fibre"] -= 1
            item["fibre"] = True
            return _done(f"{item['name']}: fibre uplink run to the network row")
        return _err("That cable does not fit this machine")
    if op == "uncable":
        what = str(payload.get("cable") or "")
        if what == "power" and item["feeds"]:
            item["feeds"].pop()
            colo["cables"]["power"] += 1
            item["on"] = item["on"] and bool(item["feeds"])
            return _done(f"{item['name']}: a power cord pulled")
        if what == "net" and item["uplink"]:
            item["uplink"] = 0
            colo["cables"]["patch"] += 1
            return _done(f"{item['name']}: patch cable pulled")
        if what == "fibre" and item["fibre"]:
            item["fibre"] = False
            colo["cables"]["fibre"] += 1
            return _done(f"{item['name']}: fibre pulled")
        return _err("Nothing to unplug")
    if op == "power":
        want = bool(payload.get("on"))
        if not want:
            item["on"] = False
            return _done(f"{item['name']} switched off")
        if not item["bay"] or not item["feeds"]:
            return _err("Rack it and plug in a power cord first")
        if colo["racks"][item["bay"]]["tripped"]:
            return _err(f"The {item['bay']} breaker is tripped: reset it first")
        if not any(_feed_live(hall, f) for f in item["feeds"]):
            return _err("That feed is dead: check the UPS and the utility supply")
        item["on"] = True
        tripped = _trip_if_overloaded(hall, colo, item["bay"])
        return _done(tripped or f"{item['name']} powered on", tripped=bool(tripped))
    if op == "repair":
        if not item["failed"]:
            return _err(f"{item['name']} has nothing to repair")
        if colo["fankits"] < 1:
            return _err("You have no spare fan kit: order one")
        colo["fankits"] -= 1
        item["failed"] = False
        return _done(f"{item['name']}: fan swapped, back in service")
    if op == "unmount":
        if not item["bay"]:
            return _err("It is not racked")
        if item["on"] or item["feeds"] or item["uplink"] or item["fibre"]:
            return _err("Switch it off and pull every cable first")
        if item["kind"] == "switch" and any(i["uplink"] == item["id"] for i in colo["items"]):
            return _err("Pull the patch cables that run to this switch first")
        item["bay"], item["u"] = "", 0
        return _done(f"{item['name']} taken out to the store")
    if op == "sell":
        if item["bay"]:
            return _err("Take it out of the rack before selling it")
        price = CATALOG[item["item"]][1] // 2
        colo["items"].remove(item)
        colo["coins"] += price
        return _done(f"{item['name']} sold for {price} coins")
    return _err(f"Unknown build action: {op}")


def view(hall: dict) -> dict:
    colo = ensure(hall)
    return {
        "coins": int(colo["coins"]), "reputation": colo["reputation"], "earned": colo["earned"],
        "per_hour": income(hall, colo), "tick_seconds": TICK_SECONDS,
        "bays": list(BAYS), "racks": colo["racks"], "rack_units": RACK_UNITS,
        "items": [{**i, "units": CATALOG[i["item"]][3], "watts": CATALOG[i["item"]][4],
                   "online": online(hall, colo, i), "problem": why_offline(hall, colo, i) if i["bay"] else ""}
                  for i in colo["items"]],
        "orders": [{**o, "name": CATALOG[o["item"]][0], "eta_seconds": max(0, round(o["eta"] - _now()))} for o in colo["orders"]],
        "cables": colo["cables"], "fankits": colo["fankits"],
        "heat_w": heat_watts(hall, colo), "cooling_w": cooling_watts(hall, colo),
        "catalog": [{"id": k, "name": v[0], "price": v[1], "kind": v[2], "units": v[3], "watts": v[4]} for k, v in CATALOG.items()],
        "contracts": [{"id": k, "name": v[0], "needs": v[1], "pay": v[2], "reputation": v[3],
                       "signed": k in colo["contracts"], "served": k in served(hall, colo)} for k, v in CONTRACTS.items()],
        "goals": [{"id": k, "text": v[0], "reward": v[1], "done": k in colo["goals"]} for k, v in GOALS.items()],
        "events": colo["events"][-6:],
        "busy": bool(colo["orders"]) or any(i["state"] == "burning" for i in colo["items"]) or income(hall, colo) > 0,
    }
