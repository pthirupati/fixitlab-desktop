"""Messaging (Kafka and RabbitMQ) and web front-end (Nginx, HAProxy, TLS, Vault) tracks."""
from __future__ import annotations

import json

from .kit import command, fail, install, lines, mk, ok, opt, put, read, world

# --------------------------------------------------------------------------- Kafka
KAFKA_LIMITS = ["kafka-topics.sh, kafka-consumer-groups.sh, kafka-configs.sh and kafka-server-start.sh are modelled for describe, alter "
                "and reset operations; no records are produced or consumed and no JVM runs."]


def _kafka(state, topics: dict, groups: dict, brokers=(1, 2, 3)):
    install(state, "kafka", {"topics": topics, "groups": groups, "brokers": {str(b): True for b in brokers}},
            bins=("kafka-topics.sh", "kafka-consumer-groups.sh", "kafka-configs.sh", "kafka-server-start.sh"))


def _topic(partitions=3, rf=3, retention=604800000, min_isr=2):
    return {"partitions": partitions, "rf": rf, "retention.ms": retention, "min.insync.replicas": min_isr}


def _isr(w, t):
    up = sum(w["brokers"].values())
    return min(w["topics"][t]["rf"], up)


@command("kafka-topics.sh", "kafka")
def kafka_topics(state, w, a):
    if "--list" in a:
        return ok("\n".join(sorted(w["topics"])))
    name = opt(a, "--topic")
    if name and name not in w["topics"]:
        return fail(f"Error: topic '{name}' does not exist")
    if "--describe" in a:
        out = []
        for t in [name] if name else sorted(w["topics"]):
            c = w["topics"][t]
            if "--under-replicated-partitions" in a and _isr(w, t) >= c["rf"]:
                continue
            out.append(f"Topic: {t}\tPartitionCount: {c['partitions']}\tReplicationFactor: {c['rf']}\t"
                       f"Configs: retention.ms={c['retention.ms']},min.insync.replicas={c['min.insync.replicas']}")
            up = [b for b, alive in w["brokers"].items() if alive]
            out += [f"\tPartition: {p}\tLeader: {up[p % len(up)] if up else 'none'}\tReplicas: {','.join(list(w['brokers'])[:c['rf']])}\t"
                    f"Isr: {','.join(up[:_isr(w, t)])}" for p in range(c["partitions"])]
        return ok("\n".join(out))
    if "--alter" in a and name:
        n = int(opt(a, "--partitions", "0") or 0)
        if n <= w["topics"][name]["partitions"]:
            return fail("Error: the number of partitions can only be increased")
        w["topics"][name]["partitions"] = n
        return ok("")
    if "--delete" in a and name:
        del w["topics"][name]
        return ok("")
    return fail("kafka-topics.sh: use --list, --describe, --alter --partitions or --delete")


@command("kafka-configs.sh", "kafka")
def kafka_configs(state, w, a):
    name = opt(a, "--entity-name")
    if name not in w["topics"]:
        return fail(f"Error: topic '{name}' does not exist")
    c = w["topics"][name]
    if "--describe" in a:
        return ok(f"Dynamic configs for topic {name}:\n  retention.ms={c['retention.ms']}\n  min.insync.replicas={c['min.insync.replicas']}")
    add = opt(a, "--add-config")
    if "--alter" in a and add:
        for pair in add.split(","):
            k, _, v = pair.partition("=")
            if k not in ("retention.ms", "min.insync.replicas") or not v.lstrip("-").isdigit():
                return fail(f"Error: invalid config {pair}")
            c[k] = int(v)
        return ok(f"Completed updating config for topic {name}.")
    return fail("kafka-configs.sh: use --describe or --alter --add-config")


@command("kafka-consumer-groups.sh", "kafka")
def kafka_groups(state, w, a):
    name = opt(a, "--group")
    if "--list" in a:
        return ok("\n".join(sorted(w["groups"])))
    g = w["groups"].get(name)
    if g is None:
        return fail(f"Error: consumer group '{name}' does not exist")
    parts = w["topics"][g["topic"]]["partitions"]
    if "--describe" in a:
        head = "GROUP\tTOPIC\tPARTITION\tCURRENT-OFFSET\tLOG-END-OFFSET\tLAG\tCONSUMER-ID"
        rows = []
        for p in range(parts):
            end = g["end"][p % len(g["end"])]
            cur = g["offsets"][p % len(g["offsets"])]
            owner = f"consumer-{p % g['members'] + 1}" if g["members"] else "-"
            rows.append(f"{name}\t{g['topic']}\t{p}\t{cur}\t{end}\t{max(end - cur, 0)}\t{owner}")
        idle = max(g["members"] - parts, 0)
        note = f"\n{idle} member(s) have no partition assigned" if idle else ""
        return ok("\n".join([head, *rows]) + note)
    if "--reset-offsets" in a:
        if g["members"]:
            return fail(f"Error: Assignments can only be reset if the group '{name}' is inactive, but the current state is Stable.")
        if "--to-latest" in a:
            to = list(g["end"])
        elif opt(a, "--to-offset").isdigit():
            to = [int(opt(a, "--to-offset"))] * len(g["end"])
        elif "--to-earliest" in a:
            to = [0] * len(g["end"])
        else:
            return fail("Error: give --to-latest, --to-earliest or --to-offset N")
        if "--execute" in a:
            g["offsets"] = to
        return ok("NEW-OFFSET " + " ".join(map(str, to)) + ("" if "--execute" in a else "\n(dry run: add --execute)"))
    return fail("kafka-consumer-groups.sh: use --list, --describe or --reset-offsets")


@command("kafka-server-start.sh", "kafka")
def kafka_start(state, w, a):
    broker = next((x.split("server-")[-1].split(".")[0] for x in a if "server-" in x), "")
    if broker not in w["brokers"]:
        return fail("usage: kafka-server-start.sh -daemon /etc/kafka/server-<id>.properties")
    props = dict(x.split("=", 1) for x in lines(state, f"/etc/kafka/server-{broker}.properties") if "=" in x)
    if props.get("broker.id") != broker or not props.get("log.dirs", "").startswith("/var/lib/kafka"):
        return fail(f"[ERROR] Exiting Kafka: invalid broker.id or log.dirs in server-{broker}.properties")
    w["brokers"][broker] = True
    return ok("")


def _kafka_isr_setup(state):
    _kafka(state, {"orders": _topic(3, 3, min_isr=3), "audit": _topic(1, 3, min_isr=2)}, {})
    world(state, "kafka")["brokers"]["3"] = False
    put(state, "/etc/kafka/server-3.properties", "broker.id=3\nlog.dirs=/tmp/kafka-logs\nzookeeper.connect=zk:2181\n")


mk("messaging", "msg-kafka-under-replicated", "medium", "Kafka Producers Fail: Not Enough In-Sync Replicas",
   ticket="Producers of the orders topic get NotEnoughReplicasException. Bring the cluster back to full replication and leave orders able "
          "to survive one broker being down.",
   symptom="NOT_ENOUGH_REPLICAS on orders; broker 3 is gone.",
   hints=["`kafka-topics.sh --describe --under-replicated-partitions` shows which replicas left the ISR.",
          "Broker 3 is down. Its properties file is /etc/kafka/server-3.properties.",
          "Data belongs under /var/lib/kafka, not /tmp. Fix log.dirs, then start the broker.",
          "min.insync.replicas equal to the replication factor means one lost broker stops all writes; 2 of 3 is usual.",
          "sed -i 's#/tmp/kafka-logs#/var/lib/kafka/logs#' /etc/kafka/server-3.properties; kafka-server-start.sh -daemon "
          "/etc/kafka/server-3.properties; kafka-configs.sh --alter --entity-type topics --entity-name orders --add-config min.insync.replicas=2"],
   setup=_kafka_isr_setup,
   tasks=[("Broker 3 is running again", lambda s: (world(s, "kafka")["brokers"]["3"], "broker 3 is down")),
          ("No partition is under-replicated", lambda s: (all(_isr(world(s, "kafka"), t) >= c["rf"] for t, c in world(s, "kafka")["topics"].items()),
                                                         "some partitions have fewer in-sync replicas than their replication factor")),
          ("orders tolerates one broker down (min.insync.replicas is 2)",
           lambda s: (world(s, "kafka")["topics"].get("orders", {}).get("min.insync.replicas") == 2, "min.insync.replicas of orders is not 2"))],
   keep=("Both topics still exist with replication factor 3",
         lambda s: (all(world(s, "kafka")["topics"].get(t, {}).get("rf") == 3 for t in ("orders", "audit")), "a topic was removed or changed")),
   fix=["sed -i 's#/tmp/kafka-logs#/var/lib/kafka/logs#' /etc/kafka/server-3.properties",
        "kafka-server-start.sh -daemon /etc/kafka/server-3.properties",
        "kafka-configs.sh --alter --entity-type topics --entity-name orders --add-config min.insync.replicas=2"],
   partial=[["kafka-configs.sh --alter --entity-type topics --entity-name orders --add-config min.insync.replicas=2"]],
   damage=[["kafka-topics.sh --delete --topic audit"]], limits=KAFKA_LIMITS, learn=["ISR and min.insync.replicas"])


def _kafka_lag_setup(state):
    _kafka(state, {"clicks": _topic(2, 3)}, {"analytics": {"topic": "clicks", "members": 4, "offsets": [100, 120], "end": [90000, 91000]}})
    put(state, "/etc/analytics/consumer.env", "CONSUMERS=4\n")


mk("messaging", "msg-kafka-consumer-lag", "medium", "Consumer Lag Grows Although More Consumers Were Added",
   ticket="The analytics group is hours behind on clicks. Someone scaled it from 2 to 4 consumers and nothing improved. Give every consumer "
          "work. The offsets must not be reset: every record has to be processed. (`analyticsctl apply` re-reads /etc/analytics/consumer.env.)",
   symptom="Lag keeps growing; two of the four consumers are idle.",
   hints=["`kafka-consumer-groups.sh --describe --group analytics` shows lag and which consumer owns each partition.",
          "A partition goes to only one consumer of a group.", "The topic has 2 partitions: the other consumers cannot get any.",
          "Partitions can be increased with kafka-topics.sh --alter.", "kafka-topics.sh --alter --topic clicks --partitions 4"],
   setup=_kafka_lag_setup,
   tasks=[("clicks has at least 4 partitions", lambda s: (world(s, "kafka")["topics"]["clicks"]["partitions"] >= 4, "too few partitions")),
          ("Every consumer in analytics has a partition", lambda s: (world(s, "kafka")["topics"]["clicks"]["partitions"]
                                                                   >= world(s, "kafka")["groups"]["analytics"]["members"], "some consumers are idle")),
          ("The group can use all four consumers", lambda s: (4 <= world(s, "kafka")["topics"]["clicks"]["partitions"] <= 12,
                                                             "use between 4 and 12 partitions: partitions can never be reduced"))],
   keep=("No unprocessed record was skipped", lambda s: (world(s, "kafka")["groups"]["analytics"]["offsets"] == [100, 120], "offsets were reset")),
   fix=["kafka-consumer-groups.sh --describe --group analytics", "kafka-topics.sh --alter --topic clicks --partitions 4"],
   partial=[["kafka-topics.sh --alter --topic clicks --partitions 3"], ["kafka-topics.sh --alter --topic clicks --partitions 200"]],
   damage=[], limits=KAFKA_LIMITS, learn=["Partitions bound consumer parallelism"])
# a lab needs one damage case: resetting offsets once the consumers are stopped
from apps.labs.provisioner.simulation.linux_labs import LABS as _LABS  # noqa: E402


def _stop_consumers(state, w, a):
    env = dict(x.split("=", 1) for x in lines(state, "/etc/analytics/consumer.env") if "=" in x)
    w["groups"]["analytics"]["members"] = int(env.get("CONSUMERS", "0") or 0)
    return ok("consumers now: " + str(w["groups"]["analytics"]["members"]))


command("analyticsctl", "kafka")(_stop_consumers)
_LABS["msg-kafka-consumer-lag"].damage.append(
    ["sed -i 's/4/0/' /etc/analytics/consumer.env", "analyticsctl apply",
     "kafka-consumer-groups.sh --group analytics --topic clicks --reset-offsets --to-latest --execute"])


# --------------------------------------------------------------------------- RabbitMQ
RABBIT_LIMITS = ["rabbitmqctl is modelled for queues, policies, permissions and users; no AMQP connections are made."]


def _rabbit(state, queues, users, extra=None):
    install(state, "rabbit", {"queues": queues, "users": users, "policies": {}, **(extra or {})}, bins=("rabbitmqctl",))


@command("rabbitmqctl", "rabbit")
def rabbitmqctl(state, w, a):
    if not a:
        return fail("usage: rabbitmqctl <command>")
    sub, rest = a[0], [x for x in a[1:] if not x.startswith("--")]
    if sub == "list_queues":
        return ok("name\tmessages\tconsumers\tdurable\n" + "\n".join(
            f"{n}\t{q['messages']}\t{q['consumers']}\t{str(q['durable']).lower()}" for n, q in sorted(w["queues"].items())))
    if sub == "list_policies":
        return ok("\n".join(f"{n}\t{p['pattern']}\t{json.dumps(p['definition'])}" for n, p in w["policies"].items()))
    if sub == "set_policy" and len(rest) >= 3:
        try:
            definition = json.loads(rest[2])
        except ValueError:
            return fail("Error: the policy definition is not valid JSON")
        w["policies"][rest[0]] = {"pattern": rest[1], "definition": definition}
        return ok(f'Setting policy "{rest[0]}" for pattern "{rest[1]}"')
    if sub == "purge_queue" and rest and rest[0] in w["queues"]:
        w["queues"][rest[0]]["messages"] = 0
        return ok(f"Purging queue '{rest[0]}'")
    if sub == "list_permissions":
        return ok("\n".join(f"{n}\t" + "\t".join(u["perm"]) for n, u in w["users"].items()))
    if sub == "set_permissions" and len(rest) == 4 and rest[0] in w["users"]:
        w["users"][rest[0]]["perm"] = rest[1:]
        return ok(f'Setting permissions for user "{rest[0]}"')
    return fail(f"rabbitmqctl: '{sub}' is not available here (list_queues, list_policies, set_policy, list_permissions, set_permissions)")


def _policy_for(state, queue):
    import re

    for p in world(state, "rabbit")["policies"].values():
        try:
            if re.search(p["pattern"], queue):
                return p["definition"]
        except re.error:
            continue
    return {}


def _rabbit_dlx_setup(state):
    _rabbit(state, {"invoices": {"messages": 48000, "consumers": 1, "durable": True}, "invoices.dead": {"messages": 0, "consumers": 1, "durable": True}},
            {"billing": {"perm": ["^invoices.*", "^invoices.*", "^invoices.*"]}})


mk("messaging", "msg-rabbit-poison-dead-letter", "medium", "One Bad Message Loops Forever and the Queue Backs Up",
   ticket="A malformed invoice is redelivered endlessly. Give the invoices queue a delivery limit and send rejected messages to invoices.dead "
          "through a policy. Do not drop the 48,000 waiting messages.",
   symptom="invoices keeps growing and one message is redelivered thousands of times.",
   hints=["`rabbitmqctl list_queues` and `list_policies` show the state.", "Dead-lettering is set by a policy matching the queue name.",
          "The keys are dead-letter-exchange, dead-letter-routing-key and delivery-limit.",
          "The default exchange \"\" routes to the queue named by the routing key. Match only invoices, not invoices.dead.",
          "rabbitmqctl set_policy dlx '^invoices$' '{\"dead-letter-exchange\":\"\",\"dead-letter-routing-key\":\"invoices.dead\",\"delivery-limit\":5}'"],
   setup=_rabbit_dlx_setup,
   tasks=[("invoices has a dead-letter exchange", lambda s: ("dead-letter-exchange" in _policy_for(s, "invoices"), "no dead-letter policy matches invoices")),
          ("Rejected messages land in invoices.dead", lambda s: (_policy_for(s, "invoices").get("dead-letter-routing-key") == "invoices.dead",
                                                                "the routing key does not lead to invoices.dead")),
          ("Redelivery is limited", lambda s: (1 <= int(_policy_for(s, "invoices").get("delivery-limit", 0) or 0) <= 20, "no delivery-limit between 1 and 20"))],
   keep=("Waiting messages are kept and the dead queue does not dead-letter to itself",
         lambda s: (world(s, "rabbit")["queues"]["invoices"]["messages"] == 48000 and not _policy_for(s, "invoices.dead"),
                    "messages were purged or the policy also matches invoices.dead")),
   fix=["rabbitmqctl set_policy dlx '^invoices$' '{\"dead-letter-exchange\":\"\",\"dead-letter-routing-key\":\"invoices.dead\",\"delivery-limit\":5}'",
        "rabbitmqctl list_policies"],
   partial=[["rabbitmqctl set_policy dlx '^invoices$' '{\"dead-letter-exchange\":\"\"}'"]],
   damage=[["rabbitmqctl purge_queue invoices"]], limits=RABBIT_LIMITS, learn=["Dead-letter exchanges", "Delivery limits"])


def _rabbit_perm_setup(state):
    _rabbit(state, {"shipments": {"messages": 12, "consumers": 0, "durable": True}},
            {"shipping": {"perm": ["", "", ""]}, "admin": {"perm": [".*", ".*", ".*"]}})


mk("messaging", "msg-rabbit-access-refused", "easy", "Consumer Fails With ACCESS_REFUSED",
   ticket="The shipping service cannot declare or read its queues. Grant it what it needs for queues starting with shipments, and nothing else.",
   symptom="ACCESS_REFUSED - access to queue 'shipments' refused for user 'shipping'.",
   hints=["`rabbitmqctl list_permissions` shows configure, write and read patterns.", "Empty patterns allow nothing. Set configure, write and read to cover just what the service needs.",
          "set_permissions takes the user and three regular expressions.", "Anchor the pattern: ^shipments. Without the anchor other queue names would match too.",
          "rabbitmqctl set_permissions shipping '^shipments' '^shipments' '^shipments'"],
   setup=_rabbit_perm_setup,
   tasks=[("shipping may configure its queues", lambda s: (world(s, "rabbit")["users"]["shipping"]["perm"][0] == "^shipments", "configure is not ^shipments")),
          ("shipping may write to them", lambda s: (world(s, "rabbit")["users"]["shipping"]["perm"][1] == "^shipments", "write is not ^shipments")),
          ("shipping may read them", lambda s: (world(s, "rabbit")["users"]["shipping"]["perm"][2] == "^shipments", "read is not ^shipments"))],
   keep=("Other accounts and messages are unchanged",
         lambda s: (world(s, "rabbit")["users"]["admin"]["perm"] == [".*"] * 3 and world(s, "rabbit")["queues"]["shipments"]["messages"] == 12,
                    "the admin account or the queue was changed")),
   fix=["rabbitmqctl list_permissions", "rabbitmqctl set_permissions shipping '^shipments' '^shipments' '^shipments'"],
   partial=[["rabbitmqctl set_permissions shipping '.*' '.*' '.*'"]], damage=[["rabbitmqctl purge_queue shipments"]],
   limits=RABBIT_LIMITS, learn=["Permission patterns and least privilege"])

# --------------------------------------------------------------------------- Nginx, HAProxy, TLS, Vault
WEB_LIMITS = ["nginx, haproxy, openssl, certbot and vault are modelled for the checks and reloads used here; certificates are "
              "text records with a subject and dates, not real keys, and no network traffic is sent."]
APPS = {"10.0.0.11:8080": True, "10.0.0.12:8080": True, "10.0.0.13:9000": False}


def _web(state, files, extra=None):
    install(state, "web", {"running": {}, "sealed": False, "given": [], "policy": "", **(extra or {})}, files, bins=("nginx", "haproxy", "openssl", "certbot", "vault"))


def _servers(text_lines, word="server"):
    out = []
    for x in text_lines:
        p = x.rstrip(";").split()
        if p and p[0] == word:
            out.append(next((t for t in p[1:] if ":" in t), p[1] if len(p) > 1 else ""))
    return out


@command("nginx", "web")
def nginx(state, w, a):
    text = read(state, "/etc/nginx/nginx.conf")
    body = lines(state, "/etc/nginx/nginx.conf")
    bad = text.count("{") != text.count("}") or any(not x.endswith((";", "{", "}")) for x in body)
    if "-t" in a:
        return fail("nginx: [emerg] unexpected end of file or missing \";\" in /etc/nginx/nginx.conf\nnginx: configuration file test failed") \
            if bad else ok("nginx: configuration file /etc/nginx/nginx.conf test is successful")
    if a[:2] == ["-s", "reload"]:
        if bad:
            return fail("nginx: [emerg] the new configuration is not valid; the old one stays in use")
        w["running"]["nginx"] = _servers(body)
        return ok("")
    return fail("nginx: use -t or -s reload")


@command("haproxy", "web")
def haproxy(state, w, a):
    body = lines(state, "/etc/haproxy/haproxy.cfg")
    if "-c" in a:
        return ok("Configuration file is valid") if _servers(body) else fail("[ALERT] no server in backend")
    if "-sf" in a or "reload" in a:
        w["running"]["haproxy"] = _servers(body)
        w["running"]["haproxy_cfg"] = body
        return ok("".join(f"Server app/{i} is {'UP' if APPS.get(s) else 'DOWN'}\n" for i, s in enumerate(_servers(body), 1)))
    return fail("haproxy: use -c -f FILE to check or -sf to reload")


def _nginx_up_setup(state):
    _web(state, {"/etc/nginx/nginx.conf": "events {}\nhttp {\n  upstream app {\n    server 10.0.0.11:8080;\n    server 10.0.0.13:9000\n  }\n"
                                          "  server {\n    listen 80;\n    location / { proxy_pass http://app; }\n  }\n}\n"})
    world(state, "web")["running"]["nginx"] = ["10.0.0.13:9000"]


def _upstream(s):
    return [x for x in world(s, "web")["running"].get("nginx", []) if ":" in x]


mk("web-tls", "web-nginx-502-upstream", "easy", "Nginx Answers 502 and the New Configuration Will Not Load",
   ticket="The application moved to 10.0.0.11 and 10.0.0.12, port 8080. Nginx still sends traffic to the old host and returns 502.",
   symptom="502 Bad Gateway; nginx -s reload refuses the edited file.",
   hints=["`nginx -t` names the problem with the file.", "Every directive ends with a semicolon. Run nginx -t after each edit to find a missing one.", "The old address 10.0.0.13:9000 no longer serves.",
          "Replace it with 10.0.0.12:8080; then test and reload.",
          "sed -i 's/server 10.0.0.13:9000/server 10.0.0.12:8080;/' /etc/nginx/nginx.conf; nginx -t; nginx -s reload"],
   setup=_nginx_up_setup,
   tasks=[("The old backend is out of service", lambda s: (bool(_upstream(s)) and "10.0.0.13:9000" not in _upstream(s), "nginx still uses the old host")),
          ("10.0.0.11:8080 serves", lambda s: ("10.0.0.11:8080" in _upstream(s), "not in the running upstream")),
          ("10.0.0.12:8080 serves too", lambda s: ("10.0.0.12:8080" in _upstream(s), "not in the running upstream"))],
   keep=("Nginx still listens on port 80", lambda s: ("listen 80;" in read(s, "/etc/nginx/nginx.conf"), "the listen directive changed")),
   fix=["sed -i 's/server 10.0.0.13:9000/server 10.0.0.12:8080;/' /etc/nginx/nginx.conf", "nginx -s reload"],
   partial=[["sed -i 's/server 10.0.0.13:9000/server 10.0.0.12:8080;/' /etc/nginx/nginx.conf"]],
   damage=[["sed -i 's/listen 80;/listen 8888;/' /etc/nginx/nginx.conf"]], limits=WEB_LIMITS, learn=["nginx -t before reload", "upstream blocks"])


def _haproxy_setup(state):
    cfg = ("defaults\n  mode http\nfrontend fe\n  bind *:80\n  default_backend app\nbackend app\n  balance roundrobin\n"
           "  option httpchk GET /nothing\n  server a1 10.0.0.11:8080\n  server a2 10.0.0.12:8081\n")
    _web(state, {"/etc/haproxy/haproxy.cfg": cfg})
    body = [x.strip() for x in cfg.splitlines()]
    world(state, "web")["running"].update({"haproxy": _servers(body), "haproxy_cfg": body})


def _hcfg(s):
    return [x.strip() for x in world(s, "web")["running"].get("haproxy_cfg", [])]


mk("web-tls", "web-haproxy-health-checks", "medium", "HAProxy Marks Healthy Servers DOWN",
   ticket="Users see 503. Both application servers answer on port 8080 and their health endpoint is /healthz. Fix HAProxy and reload it.",
   symptom="503 Service Unavailable; backend app has no usable server.",
   hints=["Read /etc/haproxy/haproxy.cfg. Compare each server line with where the application listens.", "The health check asks for a page that does not exist.", "One server has the wrong port. Correct it and reload so the health check passes.",
          "Use `option httpchk GET /healthz`, port 8080, and make each server line end in `check`.",
          "sed -i 's#/nothing#/healthz#; s/8081/8080/; s/:8080$/:8080 check/' /etc/haproxy/haproxy.cfg; haproxy -sf"],
   setup=_haproxy_setup,
   tasks=[("The health check asks for /healthz", lambda s: ("option httpchk GET /healthz" in _hcfg(s), "the running check is not /healthz")),
          ("Both servers are on port 8080", lambda s: (sorted(world(s, "web")["running"].get("haproxy", [])) == ["10.0.0.11:8080", "10.0.0.12:8080"],
                                                       "the running servers are not the two application hosts on 8080")),
          ("Each server is health checked", lambda s: (sum(x.startswith("server ") and x.endswith(" check") for x in _hcfg(s)) == 2,
                                                       "not every server line has check"))],
   keep=("Requests are still balanced on port 80", lambda s: ("bind *:80" in read(s, "/etc/haproxy/haproxy.cfg")
                                                             and "balance roundrobin" in read(s, "/etc/haproxy/haproxy.cfg"), "frontend or balance changed")),
   fix=["sed -i 's#/nothing#/healthz#; s/8081/8080/; s/:8080$/:8080 check/' /etc/haproxy/haproxy.cfg", "haproxy -sf"],
   partial=[["sed -i 's/8081/8080/' /etc/haproxy/haproxy.cfg", "haproxy -sf"]],
   damage=[["sed -i '/balance/d' /etc/haproxy/haproxy.cfg"]], limits=WEB_LIMITS, learn=["HAProxy health checks"])


def _cert(cn, until, issuer="Corp Issuing CA"):
    return f"subject=CN = {cn}\nissuer=CN = {issuer}\nnotAfter={until}\n"


def _tls_setup(state):
    _web(state, {"/etc/nginx/nginx.conf": "events {}\nhttp {\n  server {\n    listen 443 ssl;\n    server_name shop.example.internal;\n"
                                          "    ssl_certificate /etc/pki/tls/certs/shop.crt;\n  }\n}\n",
                 "/etc/pki/tls/certs/shop.crt": _cert("shop.example.internal", "Jan  3 00:00:00 2026 GMT")})
    world(state, "web")["running"]["cert"] = read(state, "/etc/pki/tls/certs/shop.crt")


@command("openssl", "web")
def openssl(state, w, a):
    path = opt(a, "-in")
    if a[:1] == ["x509"] and read(state, path):
        return ok(read(state, path))
    return fail("openssl: use x509 -in FILE -noout -subject -enddate")


@command("certbot", "web")
def certbot(state, w, a):
    name = opt(a, "-d")
    if not a or a[0] not in ("certonly", "renew") or not name:
        return fail("certbot: use certonly -d NAME (issued by the internal ACME server)")
    put(state, f"/etc/pki/tls/certs/{name.split('.')[0]}.crt", _cert(name, "Apr  1 00:00:00 2027 GMT"))
    w["issued"] = name
    return ok(f"Successfully received certificate for {name}.")


def _served_cert(s):
    return world(s, "web")["running"].get("cert", "")


def _tls_reload(state, w, a):
    w["running"]["cert"] = read(state, "/etc/pki/tls/certs/shop.crt")
    return ok("")


command("nginx-reload-certs", "web")(_tls_reload)

mk("web-tls", "web-tls-certificate-expired", "easy", "The Shop's TLS Certificate Has Expired",
   ticket="Browsers warn about shop.example.internal. Get a new certificate from the internal ACME server and make Nginx serve it "
          "(run nginx-reload-certs after replacing the file).",
   symptom="NET::ERR_CERT_DATE_INVALID on the shop.",
   hints=["`openssl x509 -in /etc/pki/tls/certs/shop.crt -noout -enddate`", "The certificate expired. Issue a new one for the same names and reload the web server.",
          "certbot certonly -d with the exact server name.", "A new file is not served until Nginx reloads it.",
          "certbot certonly -d shop.example.internal; nginx-reload-certs"],
   setup=_tls_setup,
   tasks=[("A certificate valid into 2027 is on disk", lambda s: ("2027" in read(s, "/etc/pki/tls/certs/shop.crt"), "the file is still the expired one")),
          ("It names shop.example.internal", lambda s: ("CN = shop.example.internal" in read(s, "/etc/pki/tls/certs/shop.crt")
                                                        and "2027" in read(s, "/etc/pki/tls/certs/shop.crt"), "wrong name or still expired")),
          ("Nginx serves the new certificate", lambda s: ("2027" in _served_cert(s), "nginx still holds the old certificate"))],
   keep=("TLS stays on with the same certificate path", lambda s: ("ssl_certificate /etc/pki/tls/certs/shop.crt;" in read(s, "/etc/nginx/nginx.conf")
                                                                 and "listen 443 ssl;" in read(s, "/etc/nginx/nginx.conf"), "TLS settings changed")),
   fix=["certbot certonly -d shop.example.internal", "nginx-reload-certs"],
   partial=[["certbot certonly -d shop.example.internal"]],
   damage=[["sed -i 's/listen 443 ssl;/listen 80;/' /etc/nginx/nginx.conf"]], limits=WEB_LIMITS, learn=["Certificate expiry and reload"])


def _vault_setup(state):
    _web(state, {"/etc/vault.d/app-policy.hcl": 'path "secret/data/app/*" {\n  capabilities = ["list"]\n}\n',
                 "/root/unseal-keys.txt": "key-alpha\nkey-bravo\nkey-charlie\nkey-delta\nkey-echo\n"},
         {"sealed": True, "given": [], "policy": ""})


@command("vault", "web")
def vault(state, w, a):
    if a[:1] == ["status"]:
        out = f"Sealed          {str(w['sealed']).lower()}\nThreshold       3\nUnseal Progress {len(w['given'])}/3"
        return fail(out, 2) if w["sealed"] else ok(out)
    if a[:2] == ["operator", "unseal"] and len(a) == 3:
        if a[2] not in lines(state, "/root/unseal-keys.txt"):
            return fail("Error unsealing: invalid key")
        if a[2] not in w["given"]:
            w["given"].append(a[2])
        w["sealed"] = len(w["given"]) < 3
        return ok(f"Sealed {str(w['sealed']).lower()} ({len(w['given'])}/3)")
    if a[:2] == ["operator", "seal"]:
        w["sealed"], w["given"] = True, []
        return ok("Success! Vault is sealed.")
    if w["sealed"]:
        return fail("Error: Vault is sealed", 2)
    if a[:2] == ["policy", "write"] and len(a) == 4:
        text = read(state, a[3])
        if not text:
            return fail(f"Error opening policy file {a[3]}")
        w["policy"] = text
        return ok(f"Success! Uploaded policy: {a[2]}")
    if a[:2] == ["policy", "read"]:
        return ok(w["policy"])
    return fail("vault: use status, operator unseal KEY, policy write NAME FILE or policy read NAME")


def _caps(text):
    import re

    m = re.search(r'path "secret/data/app/\*"\s*\{\s*capabilities\s*=\s*\[([^\]]*)\]', text or "")
    return sorted(x.strip().strip('"') for x in m.group(1).split(",") if x.strip()) if m else []


mk("web-tls", "web-vault-sealed-and-policy", "medium", "Vault Is Sealed and the App Cannot Read Its Secrets",
   ticket="After the reboot the app gets 'Vault is sealed', and before that it could not read secret/data/app/db. Unseal Vault and give the "
          "app policy read access to secret/data/app/* only.",
   symptom="503 Vault is sealed.",
   hints=["`vault status` shows the seal state and threshold.", "Unsealing needs three different keys; they are in /root/unseal-keys.txt.",
          "The policy file grants list, not read. The application needs to read the secret itself.", "Edit /etc/vault.d/app-policy.hcl and upload it with vault policy write.",
          "vault operator unseal key-alpha; ... key-bravo; ... key-charlie; sed -i 's/\"list\"/\"read\"/' /etc/vault.d/app-policy.hcl; "
          "vault policy write app /etc/vault.d/app-policy.hcl"],
   setup=_vault_setup,
   tasks=[("Vault is unsealed", lambda s: (not world(s, "web")["sealed"], "Vault is sealed")),
          ("The app policy can read the app secrets", lambda s: ("read" in _caps(world(s, "web")["policy"]), "the uploaded policy has no read")),
          ("The policy grants nothing more than read", lambda s: (_caps(world(s, "web")["policy"]) == ["read"], "the uploaded policy is not read only"))],
   keep=("No wider path was granted", lambda s: ('path "*"' not in world(s, "web")["policy"] and 'path "secret/*"' not in world(s, "web")["policy"],
                                                 "the policy opens more than the app's path")),
   fix=["vault operator unseal key-alpha", "vault operator unseal key-bravo", "vault operator unseal key-charlie",
        "sed -i 's/\"list\"/\"read\"/' /etc/vault.d/app-policy.hcl", "vault policy write app /etc/vault.d/app-policy.hcl"],
   partial=[["vault operator unseal key-alpha", "vault operator unseal key-bravo", "vault operator unseal key-charlie"]],
   damage=[["printf 'path \"*\" {\\n capabilities = [\"read\"]\\n}\\npath \"secret/data/app/*\" {\\n capabilities = [\"read\"]\\n}\\n' > /etc/vault.d/app-policy.hcl",
            "vault policy write app /etc/vault.d/app-policy.hcl"]],
   limits=WEB_LIMITS, learn=["Seal and unseal", "Least-privilege policies"])
