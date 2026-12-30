"""Google Cloud CLI lessons, each on a project written for that lesson."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import after, lesson, named, see, task, where

_CONSOLE = "storage-gcp"
_PROJECT = "fixitlab-prod-247319"
_ZONE = "us-central1-a"
_HEALTH = ["130.211.0.0/22", "35.191.0.0/16"]


def _is(test, why):
    return where(_CONSOLE, test, why)


def _vm(name, machine="e2-medium", status="RUNNING", ip="10.128.0.4", tags=("web",), **more):
    return {"id": f"vm-{name}", "name": name, "zone": _ZONE, "machine_type": machine, "os": "Debian GNU/Linux 12",
            "status": status, "internal_ip": ip, "external_ip": None, "network": "vpc-prod",
            "subnet": "subnet-us-central1", "tags": list(tags), "boot_disk": name, "extra_disks": [], "_transition": None,
            **more}


def _disk(name, size=20, owner=None, boot=False):
    return {"id": f"disk-{name}", "name": name, "zone": _ZONE, "size_gb": size, "type": "pd-balanced", "state": "READY",
            "attached_to": owner, "boot": boot}


def _bucket(name, *objects, **more):
    return {"name": name, "location": "US", "storage_class": "STANDARD",
            "objects": [{"name": o, "size_kb": 64} for o in objects], **more}


def _rule(name, priority, action, protocols, sources, tags=("web",)):
    return {"id": f"fw-{name}", "name": name, "network": "vpc-prod", "direction": "INGRESS", "priority": priority,
            "action": action, "source_ranges": list(sources), "protocols": protocols, "target_tags": list(tags)}


def _project(state: dict, vms=(), disks=(), **more) -> None:
    """Replace the engine's sample project with this lesson's resources. Each instance brings its boot disk."""
    from apps.vmware_sim import gcp_model

    state["instances"] = list(vms)
    state["disks"] = [_disk(v["name"], 20, v["name"], True) for v in vms] + list(disks)
    for key in ("firewall_rules", "buckets", "snapshots", "forwarding_rules", "images", "instance_templates", "migs", "events"):
        state[key] = []
    state["broken"] = {}
    state["goal"] = {}
    state.update(more)
    gcp_model.normalize(state)


def _gcp(slug, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question,
         minutes=20):
    return lesson(slug, "GCP", level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
                  steps, question, minutes=minutes, consoles=((_CONSOLE, f"storage-{slug}"),))


# -- beginner -------------------------------------------------------------------

@world("storage-gcp-first-instance")
def _w_first(state):
    _project(state, [_vm("app01")])


def _cache(state):
    return named(state["instances"], "cache01")


FIRST = _gcp(
    "gcp-first-instance", "beginner", "Create, label and stop a server",
    "Create a small Compute Engine instance, give it a network tag and stop it when you are done.",
    "An instance is a virtual machine you rent by the second. You choose its size and zone, and stop it when it is idle.",
    "Hiring a taxi for the ride you need, and letting it go afterwards.",
    "Machines left running by accident are one of the most common cloud costs.",
    ["instance | a virtual machine", "zone | one location inside a region", "machine type | the vCPU and memory size",
     "network tag | a label firewall rules can target"],
    "flowchart LR\n  you --> create[\"create cache01\"] --> tag[\"tag: cache\"] --> stop[\"stop\"]",
    ["instances list | what exists and its status | creating a duplicate", "machine type | what you pay for | too large for the job",
     "stop | ends the compute charge | disks are still billed"],
    ["Instance not found | wrong zone or name | list instances", "Quota exceeded | project limits | delete unused or request more",
     "Still charged after stop | disks and static addresses | remove what is not needed"],
    "Teams create machines from templates, but the single command is how you learn what a template holds.",
    (see("look", "See what runs", "List the instances.", ["gcloud compute instances list"], how="STATUS shows RUNNING or TERMINATED."),
     task("create", "Create the server", "Create cache01 as e2-small in us-central1-a.",
          _is(lambda s: _cache(s).get("machine_type") == "e2-small" and _cache(s).get("zone") == _ZONE,
              "There is no e2-small instance called cache01 in us-central1-a."),
          ["gcloud compute instances create cache01 --zone=us-central1-a --machine-type=e2-small"],
          ["gcloud compute instances create NAME --zone= --machine-type="]),
     task("tag", "Tag it", "Add the network tag cache to cache01.",
          _is(lambda s: "cache" in (_cache(s).get("tags") or []), "cache01 does not carry the tag cache."),
          ["gcloud compute instances add-tags cache01 --tags=cache --zone=us-central1-a"],
          ["gcloud compute instances add-tags NAME --tags="]),
     task("stop", "Stop it", "Stop cache01 and list the instances to check.",
          after(_is(lambda s: _cache(s).get("status") in ("STOPPING", "TERMINATED"), "cache01 is still running."),
                (r"gcloud\s+compute\s+instances\s+stop", "gcloud compute instances stop")),
          ["gcloud compute instances stop cache01 --zone=us-central1-a", "gcloud compute instances list"],
          ["gcloud compute instances stop NAME --zone="])),
    ("What is still billed while an instance is stopped?",
     ["vCPU and memory", "Its persistent disks", "Nothing", "Network traffic to it"], 1, "Disks exist whether it runs or not."))


@world("storage-gcp-bucket-housekeeping")
def _w_buckets(state):
    _project(state, buckets=[_bucket("acme-logs-4821", "2023/debug.log", "2026/app.log"),
                             _bucket("acme-scratch-4821", "tmp/one.bin", "tmp/two.bin")])


def _b(state, name):
    return named(state["buckets"], name)


def _objects(state, name):
    return [o["name"] for o in _b(state, name).get("objects") or []]


BUCKETS = _gcp(
    "gcp-bucket-housekeeping", "beginner", "Keep Cloud Storage buckets tidy",
    "Make a bucket, delete one stale object and remove a scratch bucket with everything in it.",
    "A bucket is a named container for files, which are called objects. Names are shared by everyone on Google Cloud.",
    "Labelled boxes in a storeroom: add one, throw out an old paper, empty and bin the junk box.",
    "Forgotten data costs money and can leak; a careless recursive delete loses data for good.",
    ["bucket | a container for objects", "object | one stored file", "gsutil | the storage command line tool",
     "recursive | applies to everything inside"],
    "flowchart TB\n  logs[\"acme-logs-4821\"] --> old[\"2023/debug.log: delete\"]\n  logs --> new[\"2026/app.log: keep\"]\n  scratch[\"acme-scratch-4821: remove\"]",
    ["gsutil ls | shows buckets and objects | deleting blind", "gsutil rm | removes one object | removing the wrong year",
     "rm -r | removes a bucket and its content | no undo without versioning"],
    ["Bucket name taken | names are global | add a project specific suffix", "BucketNotFoundException | typing slip | list first",
     "Not empty | rb needs an empty bucket | remove the objects first"],
    "Lifecycle rules delete old objects automatically so nobody has to do it by hand.",
    (see("look", "Look first", "List the buckets and the log objects.", ["gsutil ls", "gsutil ls gs://acme-logs-4821"],
         how="Note which object is from 2023."),
     task("make", "Make a bucket", "Create gs://acme-reports-4821.",
          _is(lambda s: bool(_b(s, "acme-reports-4821")), "The bucket acme-reports-4821 does not exist."),
          ["gsutil mb gs://acme-reports-4821"], ["gsutil mb gs://NAME"]),
     task("object", "Remove the stale log", "Delete only the 2023 debug log.",
          _is(lambda s: _objects(s, "acme-logs-4821") == ["2026/app.log"], "Only 2026/app.log should remain in the log bucket."),
          ["gsutil rm gs://acme-logs-4821/2023/debug.log"], ["gsutil rm gs://BUCKET/OBJECT"]),
     task("scratch", "Remove the scratch bucket", "Delete acme-scratch-4821 and its objects, then list the buckets.",
          after(_is(lambda s: not _b(s, "acme-scratch-4821") and bool(_b(s, "acme-logs-4821")),
                    "The scratch bucket should be gone and the log bucket kept."), (r"gsutil ls", "gsutil ls")),
          ["gsutil rm -r gs://acme-scratch-4821", "gsutil ls"], ["gsutil rm -r gs://NAME"])),
    ("Why list a bucket before a recursive delete?",
     ["It is required", "There is no undo, so check what will be lost", "It makes it faster", "It frees the name"], 1,
     "Deleted objects are gone unless versioning or soft delete keeps them."))


# -- intermediate ---------------------------------------------------------------

@world("storage-gcp-resize-instance")
def _w_resize(state):
    _project(state, [_vm("etl01", "e2-small", ip="10.128.0.7", tags=("batch",))])


def _etl(state):
    return named(state["instances"], "etl01")


RESIZE = _gcp(
    "gcp-resize-instance", "intermediate", "Resize a batch server and give it scratch space",
    "Change the machine type of a stopped instance, start it again and attach a new data disk.",
    "Changing the size of an instance needs it to be stopped first. A data disk can be added while it runs.",
    "A workshop bench is replaced after hours; an extra shelf can go up any time.",
    "A batch job that runs out of memory misses its deadline.",
    ["machine type | the size of the instance", "TERMINATED | the state of a stopped instance", "persistent disk | storage outside the VM",
     "zone | a disk and its VM must share one"],
    "flowchart LR\n  stop[\"stop etl01\"] --> type[\"e2-standard-4\"] --> start[\"start\"] --> disk[\"attach etl-scratch\"]",
    ["stop | required to resize | jobs killed mid run", "set-machine-type | changes vCPU and memory | refused while running",
     "attach-disk | adds storage | the guest still has to format it"],
    ["Refused while running | type change needs a stopped VM | stop it first", "Disk in another zone | zonal resource | create it beside the VM",
     "New disk not visible | not mounted | format and mount it in the guest"],
    "Resizing is planned into a window, and the job scheduler is paused first.",
    (see("look", "Read the server", "Describe etl01.", ["gcloud compute instances describe etl01 --zone=us-central1-a"],
         how="It is an e2-small and running."),
     see("refused", "Try it while running", "Ask for the new size now and read the answer.",
         ["gcloud compute instances set-machine-type etl01 --machine-type=e2-standard-4 --zone=us-central1-a"],
         how="The instance has to be stopped first.", ok_codes=(1,)),
     task("resize", "Stop and resize", "Stop etl01 and make it e2-standard-4.",
          _is(lambda s: _etl(s).get("machine_type") == "e2-standard-4", "etl01 is still an e2-small."),
          ["gcloud compute instances stop etl01 --zone=us-central1-a",
           "gcloud compute instances set-machine-type etl01 --machine-type=e2-standard-4 --zone=us-central1-a"],
          ["Stop first, then set-machine-type."]),
     task("start", "Start it", "Start etl01 again.",
          _is(lambda s: _etl(s).get("machine_type") == "e2-standard-4" and _etl(s).get("status") in ("PROVISIONING", "RUNNING"),
              "etl01 is not running with its new size."),
          ["gcloud compute instances start etl01 --zone=us-central1-a"], ["gcloud compute instances start NAME"]),
     task("disk", "Add scratch space", "Create etl-scratch (200GB, same zone) and attach it to etl01.",
          _is(lambda s: named(s["disks"], "etl-scratch").get("attached_to") == "etl01"
              and str(named(s["disks"], "etl-scratch").get("size_gb")) == "200", "No 200GB etl-scratch disk is attached to etl01."),
          ["gcloud compute disks create etl-scratch --size=200GB --zone=us-central1-a",
           "gcloud compute instances attach-disk etl01 --disk=etl-scratch --zone=us-central1-a"],
          ["disks create, then instances attach-disk --disk="])),
    ("Which change needs a stopped instance?",
     ["Attaching a disk", "Changing the machine type", "Adding a network tag", "Taking a snapshot"], 1,
     "The hardware shape is fixed while it runs."))


@world("storage-gcp-firewall-priority")
def _w_firewall(state):
    _project(state, [_vm("web01")], firewall_rules=[
        _rule("allow-https", 1000, "ALLOW", "tcp:443", ["0.0.0.0/0"]),
        _rule("temp-block-loadtest", 900, "DENY", "tcp:443", ["0.0.0.0/0"]),
    ])


def _rules(state):
    return [r["name"] for r in state["firewall_rules"]]


FIREWALL = _gcp(
    "gcp-firewall-priority", "intermediate", "Untangle two firewall rules",
    "Find a leftover deny that beats an allow, remove it and admit load balancer health checks narrowly.",
    "VPC firewall rules are applied by priority: the lowest number that matches decides.",
    "Two signs on one door: the one the guard reads first wins.",
    "A forgotten test rule can take a website down while the allow rule looks correct.",
    ["VPC | your private network", "priority | lower numbers win", "source range | who the rule applies to",
     "target tag | which instances it applies to"],
    "flowchart LR\n  req[\"tcp 443\"] --> deny[\"900 DENY\"] -.-> allow[\"1000 ALLOW never reached\"]",
    ["priority | picks the winner | a correct allow never used", "source ranges | limit the sender | the whole internet admitted",
     "target tags | limit the receiver | rules applied to every VM"],
    ["Site unreachable | a higher priority deny | list rules and compare", "Backend unhealthy | health check ranges blocked | allow Google's two ranges",
     "Rule has no effect | wrong tag | check the instance tags"],
    "Temporary rules carry a ticket number and an end date in their description.",
    (see("list", "Read the rules", "List the firewall rules.", ["gcloud compute firewall-rules list"],
         how="Two rules speak about tcp:443."),
     task("remove", "Remove the leftover", "Delete the rule that blocks HTTPS.",
          _is(lambda s: "temp-block-loadtest" not in _rules(s) and "allow-https" in _rules(s),
              "HTTPS is still blocked, or the allow rule is gone."),
          ["gcloud compute firewall-rules delete temp-block-loadtest --quiet"], ["gcloud compute firewall-rules delete NAME"]),
     task("health", "Admit the health checks",
          "Create allow-health-checks on vpc-prod: tcp:8080 to tag web, from 130.211.0.0/22 and 35.191.0.0/16 only.",
          _is(lambda s: any(r.get("protocols") == "tcp:8080" and r.get("action") == "ALLOW"
                            and sorted(r.get("source_ranges") or []) == _HEALTH and r.get("target_tags") == ["web"]
                            for r in s["firewall_rules"]),
              "No rule admits tcp:8080 to tag web from exactly the two health check ranges."),
          ["gcloud compute firewall-rules create allow-health-checks --network=vpc-prod --allow=tcp:8080 "
           "--source-ranges=130.211.0.0/22,35.191.0.0/16 --target-tags=web"],
          ["Use --allow, --source-ranges and --target-tags."]),
     see("verify", "Read them again", "List the rules once more.", ["gcloud compute firewall-rules list"],
         how="No deny remains in front of allow-https.")),
    ("A DENY at priority 900 and an ALLOW at 1000 match the same packet. Result?",
     ["Allowed", "Denied", "Random", "Logged only"], 1, "900 is evaluated before 1000."))


# -- advanced -------------------------------------------------------------------

@world("storage-gcp-least-privilege")
def _w_iam(state):
    _project(state, [_vm("app01")], iam_bindings=[
        {"member": "user:admin@fixitlab.io", "role": "roles/owner"},
        {"member": "user:contractor@example.com", "role": "roles/owner"},
        {"member": f"serviceAccount:reporter@{_PROJECT}.iam.gserviceaccount.com", "role": "roles/editor"},
    ])


def _roles(state, who):
    return sorted(b["role"] for b in state["iam_bindings"] if b["member"].split(":", 1)[1] == who)


_REPORTER = f"reporter@{_PROJECT}.iam.gserviceaccount.com"

IAM = _gcp(
    "gcp-least-privilege", "advanced", "Trade broad project roles for narrow ones",
    "Review the project IAM policy and replace owner and editor grants with roles that fit the job.",
    "An IAM binding gives a member a role. Basic roles such as owner and editor cover almost everything.",
    "Giving a delivery driver the loading bay key, not the whole building.",
    "A leaked key of an over-powered service account hands over the project.",
    ["member | a user, group or service account", "role | a bundle of permissions", "binding | one member with one role",
     "service account | an identity for software"],
    "flowchart TB\n  c[\"contractor\"] --> v[\"roles/viewer\"]\n  r[\"reporter service account\"] --> o[\"roles/storage.objectViewer\"]",
    ["roles/owner | full control and granting access | one account can take everything", "roles/editor | change almost anything | a script deletes production",
     "predefined role | one service, one job | too narrow and a task fails"],
    ["Permission denied after the change | the job needs another permission | add the specific role",
     "Change not immediate | IAM takes a little to spread | wait and retry", "No owner left | locked out of access control | keep a named owner"],
    "Recommendations in the console show permissions that were never used.",
    (see("review", "Read the policy", "Show the project IAM policy.", [f"gcloud projects get-iam-policy {_PROJECT}"],
         how="Look for owner and editor."),
     task("contractor", "Demote the contractor", "Leave contractor@example.com with roles/viewer only.",
          _is(lambda s: _roles(s, "contractor@example.com") == ["roles/viewer"], "The contractor should hold roles/viewer and nothing else."),
          [f"gcloud projects add-iam-policy-binding {_PROJECT} --member=user:contractor@example.com --role=roles/viewer",
           f"gcloud projects remove-iam-policy-binding {_PROJECT} --member=user:contractor@example.com --role=roles/owner"],
          ["add-iam-policy-binding, then remove-iam-policy-binding, with --member and --role."]),
     task("reporter", "Narrow the service account",
          "The reporter only reads files: give it roles/storage.objectViewer instead of roles/editor, then read the policy again.",
          after(_is(lambda s: _roles(s, _REPORTER) == ["roles/storage.objectViewer"] and _roles(s, "admin@fixitlab.io") == ["roles/owner"],
                    "The reporter should hold objectViewer only, with the administrator unchanged."),
                (r"gcloud\s+projects\s+remove-iam-policy-binding.*reporter", "gcloud projects remove-iam-policy-binding for the reporter")),
          [f"gcloud projects add-iam-policy-binding {_PROJECT} --member=serviceAccount:{_REPORTER} --role=roles/storage.objectViewer",
           f"gcloud projects remove-iam-policy-binding {_PROJECT} --member=serviceAccount:{_REPORTER} --role=roles/editor",
           f"gcloud projects get-iam-policy {_PROJECT}"],
          ["A service account member starts with serviceAccount:"])),
    ("Why avoid roles/editor for a program?",
     ["It is expensive", "It can change nearly everything if the key leaks", "Programs cannot hold it", "It expires"], 1,
     "Damage is bounded by the role."))


@world("storage-gcp-bucket-lockdown")
def _w_public(state):
    _project(state, buckets=[
        _bucket("acme-invoices-4821", "2026/inv-001.pdf", uniform_access=False,
                iam=[{"member": "allUsers", "role": "roles/storage.objectViewer"}]),
    ])


def _inv(state):
    return named(state["buckets"], "acme-invoices-4821")


_BILLING = f"serviceAccount:billing@{_PROJECT}.iam.gserviceaccount.com"

LOCKDOWN = _gcp(
    "gcp-bucket-lockdown", "advanced", "Close a public bucket and keep it closed",
    "Remove anonymous access from an invoice bucket, enforce prevention and grant the billing service only.",
    "A bucket is public when allUsers holds a role on it. Public access prevention stops that from being granted again.",
    "Taking the sign off the open door and then fitting a lock that cannot be propped open.",
    "Public buckets are a well known source of data leaks.",
    ["allUsers | anyone on the internet", "uniform access | only IAM decides, no per object lists",
     "public access prevention | refuses public grants", "bucket IAM | roles on one bucket"],
    "flowchart LR\n  anon[\"anyone\"] -. removed .-> b[\"invoices\"]\n  svc[\"billing service account\"] --> b",
    ["bucket IAM | who reads the objects | strangers read invoices", "uniform access | one place to check | an object list exposes a file",
     "prevention | a guard against mistakes | the next script makes it public again"],
    ["403 for the application | it relied on public access | grant its service account", "Grant of allUsers refused | prevention is on | that is intended",
     "Still public | cached copies | wait for the cache to expire"],
    "Organisation policy can enforce prevention for every bucket at once.",
    (see("inspect", "Inspect the bucket", "Describe the invoice bucket.",
         ["gcloud storage buckets describe gs://acme-invoices-4821"], how="public_via says how strangers get in."),
     task("remove", "Remove anonymous access", "Take roles/storage.objectViewer away from allUsers.",
          _is(lambda s: not any(x["member"] == "allUsers" for x in _inv(s).get("iam") or []), "allUsers still has a role."),
          ["gcloud storage buckets remove-iam-policy-binding gs://acme-invoices-4821 --member=allUsers --role=roles/storage.objectViewer"],
          ["gcloud storage buckets remove-iam-policy-binding gs://BUCKET --member= --role="]),
     task("enforce", "Keep it closed", "Turn on uniform bucket-level access and public access prevention.",
          _is(lambda s: _inv(s).get("uniform_access") is True and _inv(s).get("public_access_prevention") == "enforced",
              "Uniform access and public access prevention are not both on."),
          ["gcloud storage buckets update gs://acme-invoices-4821 --uniform-bucket-level-access --public-access-prevention"],
          ["gcloud storage buckets update with the two flags."]),
     task("grant", "Let the billing service read", "Grant roles/storage.objectViewer to the billing service account, then describe the bucket.",
          after(_is(lambda s: [x["member"] for x in _inv(s).get("iam") or []] == [_BILLING],
                    "Only the billing service account should hold a role on the bucket."),
                (r"gcloud\s+storage\s+buckets\s+add-iam-policy-binding", "gcloud storage buckets add-iam-policy-binding")),
          [f"gcloud storage buckets add-iam-policy-binding gs://acme-invoices-4821 --member={_BILLING} --role=roles/storage.objectViewer",
           "gcloud storage buckets describe gs://acme-invoices-4821"],
          [f"The member is {_BILLING}"])),
    ("What does public access prevention do?",
     ["Encrypts objects", "Refuses grants to allUsers and allAuthenticatedUsers", "Deletes public files", "Hides the bucket name"], 1,
     "It blocks the mistake, not just the current grant."))


# -- production -----------------------------------------------------------------

@world("storage-gcp-retire-server")
def _w_retire(state):
    legacy = _vm("legacy01", ip="10.128.0.9", deletion_protection=True)
    legacy["extra_disks"] = ["legacy-data"]
    _project(state, [legacy, _vm("portal01", ip="10.128.0.10")], [_disk("legacy-data", 200, "legacy01")])


def _copied(state):
    return any(s.get("source_disk") == "legacy-data" for s in state.get("snapshots") or [])


RETIRE = _gcp(
    "gcp-retire-server", "production", "Decommission a protected server safely",
    "Copy the data disk, lift deletion protection on purpose, delete the instance and remove what survives it.",
    "Deleting an instance removes its boot disk but leaves data disks behind.",
    "Closing an office: copy the files, unlock the safety catch, hand back the keys and clear the store room.",
    "Data removed without a copy cannot come back, and disks left behind keep costing money.",
    ["deletion protection | refuses instance delete", "data disk | survives the instance", "snapshot | a copy of a disk",
     "decommission | retire for good"],
    "flowchart LR\n  snap[\"snapshot legacy-data\"] --> off[\"protection off\"] --> del[\"delete instance\"] --> disk[\"delete disk\"]",
    ["snapshot first | the way back | a request for old data fails", "protection | a deliberate pause | switched off without checking",
     "leftover disk | still billed | forgotten data lying around"],
    ["Delete refused | protection is on | confirm the server, then disable it", "Disk in use | still attached | delete the instance first",
     "Similar names | wrong server | read the name before every delete"],
    "The ticket records the snapshot name and the date it may be removed.",
    (see("inventory", "Know what belongs to it", "List instances and disks.",
         ["gcloud compute instances list", "gcloud compute disks list"], how="legacy01 is retiring; portal01 stays."),
     task("snap", "Copy the data", "Snapshot legacy-data as legacy-data-final.",
          _is(_copied, "There is no snapshot of legacy-data."),
          ["gcloud compute disks snapshot legacy-data --snapshot-names=legacy-data-final --zone=us-central1-a"],
          ["gcloud compute disks snapshot DISK --snapshot-names="]),
     see("refused", "Meet the protection", "Try to delete legacy01 and read the refusal.",
         ["gcloud compute instances delete legacy01 --zone=us-central1-a --quiet"], how="The message names the flag to use.",
         ok_codes=(1,)),
     task("delete", "Lift it and delete", "Disable deletion protection on legacy01 and delete it.",
          _is(lambda s: not named(s["instances"], "legacy01") and bool(named(s["instances"], "portal01")) and _copied(s),
              "legacy01 should be gone, portal01 kept and the snapshot present."),
          ["gcloud compute instances update legacy01 --zone=us-central1-a --no-deletion-protection",
           "gcloud compute instances delete legacy01 --zone=us-central1-a --quiet"],
          ["instances update --no-deletion-protection, then instances delete."]),
     task("disk", "Remove the leftover disk", "Delete legacy-data and list the disks.",
          after(_is(lambda s: not named(s["disks"], "legacy-data") and not named(s["instances"], "legacy01") and _copied(s),
                    "legacy-data is still there."), (r"gcloud\s+compute\s+disks\s+list", "gcloud compute disks list")),
          ["gcloud compute disks delete legacy-data --zone=us-central1-a --quiet", "gcloud compute disks list"],
          ["gcloud compute disks delete NAME"])),
    ("What happens to a data disk when its instance is deleted by default?",
     ["It is deleted too", "It stays", "It becomes a snapshot", "It moves to another VM"], 1,
     "Only disks set to auto delete go with the instance."), minutes=25)


@world("storage-gcp-cost-cleanup")
def _w_cost(state):
    _project(
        state,
        [_vm("prod01"), _vm("dev01", "n2-standard-4", ip="10.128.0.20", tags=("dev",)),
         _vm("dev02", "n2-standard-4", ip="10.128.0.21", tags=("dev",))],
        [_disk("etl-2025", 500)],
        forwarding_rules=[{"name": "fr-old-demo", "region": "us-central1", "ip": "34.72.9.9", "port": 80,
                           "target": "target-pool-demo", "backend": []}])


COST = _gcp(
    "gcp-cost-cleanup", "production", "Clear out what the project pays for and nobody uses",
    "Stop development servers, remove a dead load balancer rule and archive a large unused disk.",
    "Cloud charges follow resources that exist, used or not. Review them, keep a copy where needed and remove the rest.",
    "Clearing a rented storage unit: keep a list of what matters, stop paying for the rest.",
    "A blind cleanup removes production; no cleanup wastes budget every month.",
    ["forwarding rule | the front address of a load balancer", "unattached disk | billed although unused",
     "snapshot | cheaper copy of a disk", "label | records who owns a resource"],
    "flowchart TB\n  p[\"prod01: keep\"]\n  d[\"dev01, dev02: stop\"]\n  fr[\"old forwarding rule: delete\"]\n  disk[\"etl-2025: snapshot, delete\"]",
    ["inventory | what exists | deleting on a guess", "stop | reversible saving | disks still billed",
     "snapshot then delete | reversible cleanup | data lost for good"],
    ["Stopped but still billed | disks and addresses remain | remove the unused ones", "Someone needed it | no owner label | snapshot and announce first",
     "Cost returns | no schedule | stop development machines automatically"],
    "Budget alerts tell you about growth before the invoice does.",
    (see("inventory", "Find the waste", "List instances, disks and forwarding rules.",
         ["gcloud compute instances list", "gcloud compute disks list", "gcloud compute forwarding-rules list"],
         how="Look for dev names, an empty owner and a demo target."),
     task("stop", "Stop development", "Stop dev01 and dev02, leaving prod01 running.",
          _is(lambda s: all(named(s["instances"], n).get("status") in ("STOPPING", "TERMINATED") for n in ("dev01", "dev02"))
              and named(s["instances"], "prod01").get("status") == "RUNNING", "Both dev servers should be off and prod01 running."),
          ["gcloud compute instances stop dev01 --zone=us-central1-a", "gcloud compute instances stop dev02 --zone=us-central1-a"],
          ["gcloud compute instances stop NAME"]),
     task("rule", "Remove the dead front end", "Delete the forwarding rule of the old demo.",
          _is(lambda s: not named(s["forwarding_rules"], "fr-old-demo"), "fr-old-demo still exists."),
          ["gcloud compute forwarding-rules delete fr-old-demo --quiet"], ["gcloud compute forwarding-rules delete NAME"]),
     task("disk", "Archive the unused disk", "Snapshot etl-2025, delete the disk and list the snapshots.",
          after(_is(lambda s: not named(s["disks"], "etl-2025") and any(x.get("source_disk") == "etl-2025" for x in s.get("snapshots") or []),
                    "The disk should be gone with a snapshot of it kept."), (r"gcloud\s+compute\s+snapshots\s+list", "gcloud compute snapshots list")),
          ["gcloud compute disks snapshot etl-2025 --snapshot-names=etl-2025-archive --zone=us-central1-a",
           "gcloud compute disks delete etl-2025 --zone=us-central1-a --quiet", "gcloud compute snapshots list"],
          ["Snapshot first, then delete."])),
    ("What makes deleting an unused disk reversible?",
     ["Stopping a VM", "Taking a snapshot first", "Renaming it", "Using --quiet"], 1, "The snapshot can create the disk again."),
    minutes=25)


ANSWER_ONLY: tuple = ()
LESSONS = (FIRST, BUCKETS, RESIZE, FIREWALL, IAM, LOCKDOWN, RETIRE, COST)
