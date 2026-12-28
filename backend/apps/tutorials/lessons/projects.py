"""Cross-technology projects: from requirements to closure, with failure cases, every stage checked on the machine."""
from __future__ import annotations

from apps.labs.provisioner.simulation import lw_net
from apps.labs.provisioner.simulation.linux_labs import add_unit, mkdir, mkfile, start_unit

from .base import Lesson, quiz, run, task
from .util import engine_task, group_of, mode, service_is, text_of


def _mentions(env, path: str, *words: str):
    text = (text_of(env, path) or "").lower()
    missing = [w for w in words if w not in text]
    return not missing, f"{path} does not mention: {', '.join(missing)}."


# =========================================================================== 1: a service, requirements to closure
_CONF = "/etc/orders/orders.conf"
_REQ = """Requirements: orders service
- runs as its own system account "orders" with no login shell
- data in /var/lib/orders, readable only by that account and its group
- listens on TCP 8080, open in the firewall, also after a reboot
- starts at boot
- configuration readable by the service, by nobody else
- the database has moved: DB_HOST must be db-new, with a way back
- the nightly report unit has been failing since the last release
"""


def _unit(name: str, exe: str) -> str:
    return (f"[Unit]\nDescription={name}\nAfter=network.target\n\n[Service]\nType=simple\nUser=orders\nExecStart={exe}\n"
            "Restart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _orders_setup(env):
    s = env.state
    mkfile(s, "/root/REQUIREMENTS.md", _REQ)
    mkdir(s, "/opt/orders/bin", "755", "root")
    mkfile(s, "/opt/orders/bin/orders-api", "#!/bin/bash\nexec sleep infinity\n", "755")
    mkfile(s, "/opt/orders/bin/report", "#!/bin/bash\nexec sleep infinity\n", "644")
    mkdir(s, "/etc/orders", "755", "root")
    mkfile(s, _CONF, "PORT=8080\nDB_HOST=db-old\n", "666")
    add_unit(s, "orders-api", _unit("Orders API", "/opt/orders/bin/orders-api"))
    add_unit(s, "orders-report", _unit("Orders report", "/opt/orders/bin/report"), enabled="enabled")
    start_unit(s, "orders-report")
    lw_net.fw(s)


def _account(env):
    user = env.state.users.get("orders")
    if user is None:
        return False, "There is no account named orders."
    return user.shell.endswith("nologin"), "orders must not have a login shell."


def _data_dir(env):
    path = "/var/lib/orders"
    if mode(env, path) != "750" or group_of(env, path) != "orders":
        return False, f"{path} should be mode 750, owned by orders."
    return True, ""


def _deployed(env):
    if not _account(env)[0]:
        return False, "Create the service account first."
    return service_is(env, "orders-api", active="active", enabled="enabled"), "orders-api is not both active and enabled."


def _published(env):
    f = lw_net.fw(env.state)
    return all("8080/tcp" in f[side]["public"]["ports"] for side in ("run", "perm")), "8080/tcp must be open now and permanently."


def _secured(env):
    return mode(env, _CONF) == "640" and group_of(env, _CONF) == "orders", f"{_CONF} should be mode 640 with group orders."


def _report_fixed(env):
    return service_is(env, "orders-report", active="active"), "orders-report is still not running."


def _changed(env):
    if "DB_HOST=db-old" not in (text_of(env, _CONF + ".bak") or ""):
        return False, f"Keep the old settings in {_CONF}.bak."
    return "DB_HOST=db-new" in (text_of(env, _CONF) or ""), "DB_HOST is not db-new yet."


ORDERS = Lesson(
    slug="project-orders-service", tech="Projects", title="Project: put a service into production", level="production", minutes=45,
    summary="Requirements, design, provisioning, deployment, network, security, a failure, a change and a handover.",
    simple="A project is more than the fix: you read what is needed, plan, build, prove it, deal with what breaks and hand it over.",
    analogy="Building a shed: list, drawing, foundation, walls, lock, inspection, keys.",
    why="Real work is judged on the whole path, including the record you leave behind.",
    words=(("acceptance", "the test that a requirement is met"), ("handover", "what the next person needs"), ("rollback", "the way back")),
    diagram="flowchart LR\n  req[\"requirements\"] --> des[\"design\"] --> prov[\"provision\"] --> dep[\"deploy\"] --> sec[\"secure\"] --> fail[\"troubleshoot\"] --> chg[\"change\"] --> close[\"closure\"]",
    parts=(("account and data", "isolation", "one service can damage another"), ("unit", "keeps it running", "nothing after reboot"),
           ("handover", "operations can own it", "knowledge leaves with you")),
    failures=(("Unit fails with permission errors", "systemctl status, journalctl -u", "fix the mode or owner the log names"),
              ("Works until reboot", "is-enabled and permanent firewall rules", "make both persistent"),
              ("Change breaks the service", "compare with the backup", "restore it")),
    real_world="Each stage here is a ticket in a real delivery, and closure needs evidence for every requirement.",
    setup=_orders_setup,
    steps=(
        run("requirements", "Stage 1: requirements", "Read what was asked for.", ["cat /root/REQUIREMENTS.md"], [r"cat\s+\S*REQUIREMENTS"],
            how="Turn each line into something you can test."),
        task("design", "Stage 2: design", "Record the decisions in /root/DESIGN.txt: the account (user=orders) and the port (port=8080).",
             lambda env: _mentions(env, "/root/DESIGN.txt", "user=orders", "port=8080"),
             ["echo user=orders > /root/DESIGN.txt", "echo port=8080 >> /root/DESIGN.txt"], [">> appends a line."]),
        task("account", "Stage 3: provision the account", "Create the system account.", _account,
             ["useradd -r -s /sbin/nologin orders"], ["useradd -r creates a system account."]),
        task("data", "Stage 4: storage", "Create the data directory with the required ownership.", _data_dir,
             ["mkdir -p /var/lib/orders", "chown orders:orders /var/lib/orders", "chmod 750 /var/lib/orders"], ["mkdir, chown, chmod."]),
        task("deploy", "Stage 5: deploy", "Start the API now and at boot.", _deployed, ["systemctl enable --now orders-api"],
             ["enable --now."]),
        task("network", "Stage 6: network", "Open the port now and permanently.", _published,
             ["firewall-cmd --permanent --add-port=8080/tcp", "firewall-cmd --reload"], ["Permanent rule, then reload."]),
        run("monitor", "Stage 7: monitor", "Read the service's journal.", ["journalctl -u orders-api --no-pager"],
            [r"journalctl\s+.*orders-api"], how="This is where the next failure will explain itself."),
        task("secure", "Stage 8: security", "Restrict the configuration file.", _secured,
             [f"chgrp orders {_CONF}", f"chmod 640 {_CONF}"], ["It is currently writable by everyone."]),
        run("investigate", "Stage 9: failure case", "The report unit is failing. Find out why.", ["systemctl status orders-report"],
            [r"systemctl\s+status\s+orders-report"], ok_codes=(0, 3), how="The status names the program it cannot execute."),
        task("recover", "Stage 10: recover", "Repair the report unit and get it running.", _report_fixed,
             ["chmod 755 /opt/orders/bin/report", "systemctl restart orders-report"], ["Look at the file's mode.", "Restart after fixing."]),
        task("change", "Stage 11: change", "Point the service at db-new, keeping a copy of the old file.", _changed,
             [f"cp {_CONF} {_CONF}.bak", f"sed -i 's/db-old/db-new/' {_CONF}", "systemctl restart orders-api"],
             ["Copy first.", "sed -i 's/old/new/' FILE"]),
        quiz("risk", "Stage 12: performance and maintenance", "What is the most useful thing to monitor first for this service?",
             ["The wallpaper", "Whether port 8080 answers and the unit stays active", "The kernel build date", "The number of users in /etc/passwd"], 1,
             "Watch what the requirements promise."),
        task("closure", "Stage 13: closure", "Write /root/HANDOVER.txt naming the unit (orders-api), the port (8080) and the rollback.",
             lambda env: _mentions(env, "/root/HANDOVER.txt", "orders-api", "8080", "rollback"),
             [f"echo unit orders-api on port 8080 > /root/HANDOVER.txt", f"echo rollback: restore {_CONF}.bak >> /root/HANDOVER.txt"],
             ["Say what runs, where, and how to go back."]),
    ),
)


# =========================================================================== 2: release weekend across four technologies
_CHANGE = """Change window: before Monday's release
1. storage: vol_web_data is nearly full; free space and keep the newest snapshot
2. cloud record: bucket acme-reports-prod exists but Terraform does not manage it; adopt it, never recreate it
3. website: acme-marketing-site-prod answers 403; public read only, customer exports stay private
4. servers: web02 drifted from the sshd baseline; repair web02 only
"""
_SITE = "acme-marketing-site-prod"
_POLICY = ('{"Version":"2012-10-17","Statement":[{"Sid":"PublicReadSite","Effect":"Allow","Principal":"*",'
           '"Action":"s3:GetObject","Resource":"arn:aws:s3:::' + _SITE + '/*"}]}')


def _release_setup(env):
    mkfile(env.state, "/root/CHANGE.md", _CHANGE)


RELEASE = Lesson(
    slug="project-release-weekend", tech="Projects", title="Project: release weekend across storage, cloud, code and servers",
    level="production", minutes=60,
    summary="Four faults in NetApp, Terraform, AWS and Ansible, handled in order and closed with a record.",
    simple="One change window, several systems. Each has its own tool and its own proof.",
    analogy="Preparing a shop for opening day: the stockroom, the books, the window and the tills.",
    why="Incidents and releases rarely stay inside one technology.",
    words=(("change window", "agreed time for changes"), ("blast radius", "what a mistake could affect"), ("evidence", "output that proves the result")),
    diagram="flowchart LR\n  req[\"change ticket\"] --> na[\"NetApp\"] --> tf[\"Terraform\"] --> aws[\"AWS S3\"] --> ans[\"Ansible\"] --> close[\"closure\"]",
    parts=(("NetApp", "serves web files", "the release cannot write"), ("Terraform", "records cloud resources", "apply fails"),
           ("S3", "serves the public site", "visitors get 403"), ("Ansible", "keeps servers to the baseline", "weak SSH settings stay")),
    failures=(("A step fails half way", "stop and read the message", "do not continue to the next system"),
              ("Fix is broader than asked", "compare with the ticket", "narrow it"),
              ("No proof at closure", "collect command output as you go", "rerun the checks")),
    real_world="The systems here are separate models in one terminal; in a real estate each would have its own access and approval.",
    setup=_release_setup, cwd="/root/infra",
    consoles=(("netapp", "na-snapshot-space-reclaim"), ("terraform", "terraform-import-drift"),
              ("aws", "aws-s3-public-site-denied"), ("ansible", "ans-terminal-check-diff-fix-drift")),
    steps=(
        run("requirements", "Stage 1: requirements", "Read the change ticket.", ["cat /root/CHANGE.md"], [r"cat\s+\S*CHANGE"],
            how="Four items, each with a limit on what may be touched."),
        quiz("plan", "Stage 2: design", "What should you have before changing each system?",
             ["Nothing", "A way to check the current state and a way back", "A reboot", "A new account"], 1,
             "Look first, know how to undo."),
        run("measure", "Stage 3: storage, diagnose", "Look at the volume and its snapshots.",
            ["volume show -volume vol_web_data", "snapshot show"], [r"volume\s+show", r"snapshot\s+show"], how="Snapshots hold the space."),
        task("storage", "Stage 4: storage, fix", "Free space, keeping the newest snapshot.", engine_task("netapp", "older", "target"),
             ["snapshot delete -volume vol_web_data -snapshot vol_web_data.daily.20261019",
              "snapshot delete -volume vol_web_data -snapshot vol_web_data.daily.20261020"], ["Delete the oldest first."]),
        task("iac", "Stage 5: infrastructure as code", "Adopt the bucket and apply until the plan is clean.",
             engine_task("terraform", "adopted", "tag-applied", "converged"),
             ["terraform import aws_s3_bucket.reports acme-reports-prod", "terraform plan", "terraform apply -auto-approve"],
             ["Import, then plan, then apply."]),
        task("website", "Stage 6: cloud failure case", "Make the website readable and nothing more.",
             engine_task("aws", "pab", "policy", "least-privilege"),
             [f"aws s3api put-public-access-block --bucket {_SITE} --public-access-block-configuration "
              "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=false,RestrictPublicBuckets=false",
              f"echo '{_POLICY}' > /root/policy.json",
              f"aws s3api put-bucket-policy --bucket {_SITE} --policy file:///root/policy.json"],
             ["Block Public Access first, then the policy.", "GetObject on arn:aws:s3:::BUCKET/*."]),
        task("config", "Stage 7: servers", "Preview, repair web02 only and prove it is clean.",
             engine_task("ansible", "preview", "apply", "verify"),
             ["ansible-playbook baseline_sshd.yml --check --diff -l web02", "ansible-playbook baseline_sshd.yml -l web02",
              "ansible-playbook baseline_sshd.yml -l web02"], ["Check mode, apply, apply again."]),
        task("closure", "Stage 8: closure", "Write /root/CLOSURE.txt with one line each about storage, terraform, website and sshd.",
             lambda env: _mentions(env, "/root/CLOSURE.txt", "storage", "terraform", "website", "sshd"),
             ["echo storage: space freed > /root/CLOSURE.txt", "echo terraform: bucket imported >> /root/CLOSURE.txt",
              "echo website: public read only >> /root/CLOSURE.txt", "echo sshd: web02 repaired >> /root/CLOSURE.txt"],
             ["State what was done for each item."]),
    ),
)

LESSONS = (ORDERS, RELEASE)
