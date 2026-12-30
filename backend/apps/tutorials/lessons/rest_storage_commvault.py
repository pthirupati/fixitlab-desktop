"""Commvault lessons. `cv` stands in for Command Center actions; each lesson works on its own small CommCell."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import lesson, named, see, task, where

_CONSOLE = "storage-commvault"
_LIB = "DiskLib-01"


def _client(n, name, status="online"):
    return {"id": f"c{n}", "name": name, "os": "Linux", "ip": f"10.0.5.{n}", "status": status, "backup_health": "unprotected", "source": "Static"}


def _sub(n, client, path, policy):
    return {"id": f"sc{n}", "name": "default", "client": client, "policy": policy, "content": [path]}


def _policy(name, days, enabled=True):
    return {"id": f"sp-{name}", "name": name, "enabled": enabled, "retention_days": days, "library": _LIB}


def _commcell(state: dict, clients, subclients, policies) -> None:
    """Replace the engine's sample CommCell with this lesson's."""
    state["clients"] = list(clients)
    state["subclients"] = list(subclients)
    state["storage_policies"] = list(policies)
    for key in ("jobs", "recovery_points", "schedules", "events", "activity_log"):
        state[key] = []
    state["broken"] = {}
    state["goal"] = {}


def _saved_point(state: dict, client: str, policy: str, number: int, age_days: float) -> None:
    """A recovery point left by an earlier backup."""
    import time

    from apps.vmware_sim.commvault_engine import _record_recovery_point

    point = _record_recovery_point(state, job={"id": number, "type": "Full"}, client_name=client, policy_name=policy)
    point["created_ts"] = time.time() - age_days * 86400
    point["created"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(point["created_ts"]))


def _is(test, why):
    return where(_CONSOLE, test, why)


def _points(state, client):
    return [p for p in state["recovery_points"] if p["client"] == client]


def _restores(state):
    return [j for j in state["jobs"] if j["kind"] == "restore" and j["status"] == "completed" and j.get("verified")]


def _cv(slug, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question, minutes=20):
    return lesson(slug, "Commvault", level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question,
                  minutes=minutes, consoles=((_CONSOLE, f"storage-{slug}"),))


# =========================================================================== beginner 1: full, incremental, restore
@world("storage-commvault-first-backup-and-restore")
def _first_world(state):
    _commcell(state, [_client(21, "files01")], [_sub(1, "files01", "/srv/share", "Files-14d")], [_policy("Files-14d", 14)])


FIRST = _cv(
    "commvault-first-backup-and-restore", "beginner", "A first backup, and proof that it restores",
    "Run a full and an incremental backup of a file server, list the recovery points and restore one.",
    "A full backup copies everything; an incremental copies what changed since the last one. Each leaves a point you can return to.",
    "A complete photocopy of a binder, then only the new pages each day.",
    "A backup is only useful once something has been restored from it.",
    ["client | a protected server", "subclient | which data is protected", "recovery point | a moment you can restore", "job | one run of backup or restore"],
    "flowchart LR\n  c[\"files01\"] --> full[\"Full\"] --> rp1[\"point\"]\n  c --> inc[\"Incremental\"] --> rp2[\"point\"]\n  rp2 --> restore",
    ["subclient | chooses the data | the wrong folders are saved", "job | does the work | no new point", "verification | checks the restore | silent bad copies"],
    ["No points listed | cv jobs | run a backup", "Job failed | cv show events | read the reason", "Restore refused | cv points CLIENT | use a listed number"],
    "Check the job result every day; a schedule that silently fails protects nothing.",
    (see("look", "Who is protected?", "List clients and what is backed up.", ["cv clients", "cv show subclients"], how="files01 protects /srv/share."),
     task("full", "Full backup", "Run a Full backup of files01.", _is(lambda s: any(p["type"] == "Full" for p in _points(s, "files01")), "No full backup yet."),
          ["cv backup files01 Full"], ["cv backup CLIENT Full"]),
     task("incr", "Incremental", "Run an Incremental backup.", _is(lambda s: any(p["type"] == "Incremental" for p in _points(s, "files01")), "No incremental yet."),
          ["cv backup files01 Incremental", "cv points files01"], ["cv backup CLIENT Incremental"]),
     task("restore", "Restore", "Restore the newest point and confirm it verifies.", _is(lambda s: bool(_restores(s)), "No verified restore yet."),
          ["cv restore files01 --point 1", "cv jobs"], ["cv restore CLIENT --point 1 (1 is newest)."])),
    ("What does an incremental backup contain?",
     ["Everything again", "What changed since the last backup", "Only the operating system", "Nothing until restore"], 1,
     "That is why it is quicker and smaller than a full."))


# =========================================================================== beginner 2: schedules
@world("storage-commvault-schedule-a-new-server")
def _sched_world(state):
    _commcell(state, [_client(31, "hr01"), _client(32, "wiki01")],
              [_sub(1, "hr01", "/srv/hr", "Files-14d"), _sub(2, "wiki01", "/srv/wiki", "Files-14d")], [_policy("Files-14d", 14)])
    state["schedules"] = [{"id": "sch1", "name": "Nightly-wiki01", "client": "wiki01", "policy": "Files-14d", "type": "Incremental",
                           "cron": "0 3 * * *", "enabled": False}]


SCHEDULE = _cv(
    "commvault-schedule-a-new-server", "beginner", "Backups that run without being asked",
    "Find servers with no working schedule, create one, enable another and take the first copy now.",
    "A schedule starts a backup at set times. A disabled schedule looks configured but never runs.",
    "An alarm clock that is set but switched off.",
    "The most common reason a server has no backup is that nothing ever started one.",
    ["schedule | when backups run", "cron | minute hour day month weekday", "enabled | the schedule will run", "policy | where copies go and how long they stay"],
    "flowchart LR\n  s[\"schedule 0 1 * * *\"] --> job[\"backup job\"] --> lib[\"disk library\"]",
    ["schedule | starts jobs | no backups at all", "enabled flag | lets it run | looks fine, does nothing", "first run | a copy today | exposed until tonight"],
    ["No recent backup | cv show schedules | enable or create a schedule", "Runs at the wrong hour | read the cron fields | correct them",
     "Job rejected | cv show subclients | the client needs a subclient"],
    "Review schedules against the server list; new servers are the ones that get missed.",
    (see("look", "Check the schedules", "List clients and schedules.", ["cv clients", "cv show schedules"],
         how="hr01 has no schedule; the one for wiki01 is disabled."),
     task("create", "Schedule hr01", "Create Nightly-hr01: a Full at 01:00 every day.",
          _is(lambda s: any(x["client"] == "hr01" and x["cron"] == "0 1 * * *" and x["type"] == "Full" and x["enabled"] for x in s["schedules"]),
              "hr01 has no enabled daily 01:00 full schedule."),
          ['cv create_schedule name=Nightly-hr01 client=hr01 policy=Files-14d type=Full cron="0 1 * * *"'],
          ['cv create_schedule name= client= policy= type=Full cron="0 1 * * *"']),
     task("enable", "Enable the other", "Enable Nightly-wiki01.",
          _is(lambda s: named(s["schedules"], "Nightly-wiki01").get("enabled") is True, "Nightly-wiki01 is still disabled."),
          ["cv enable_schedule name=Nightly-wiki01"], ["cv enable_schedule name="]),
     task("now", "Do not wait until tonight", "Run a Full backup of hr01 now.", _is(lambda s: bool(_points(s, "hr01")), "hr01 has no recovery point yet."),
          ["cv backup hr01 Full"], ["cv backup CLIENT Full"])),
    ("A schedule exists but no jobs run. What do you check first?",
     ["The restore history", "Whether it is enabled", "The server's colour", "The library name"], 1, "A disabled schedule never fires."))


# =========================================================================== intermediate 1: library full
@world("storage-commvault-backup-waiting-for-space")
def _space_world(state):
    _commcell(state, [_client(41, "media01")], [_sub(1, "media01", "/srv/media", "Files-14d")], [_policy("Files-14d", 14)])
    library = next(x for x in state["libraries"] if x["name"] == _LIB)
    library.update(capacity_gb=2000, used_gb=1950, reserve_gb=50)


SPACE = _cv(
    "commvault-backup-waiting-for-space", "intermediate", "A backup that neither fails nor finishes",
    "Read why a job is waiting, add capacity to the disk library and watch the same job complete.",
    "A library keeps a reserve free. When only the reserve is left, new jobs wait for space.",
    "A full car park with a queue at the barrier: the cars are not turned away, they are stuck.",
    "A waiting job raises no failure, so it is easy to miss until the backup window is over.",
    ["library | where backup data is stored", "reserve | space jobs may not use", "waiting | held until a resource is free", "capacity | total size"],
    "flowchart LR\n  job --> q{\"free above reserve?\"}\n  q -- no --> wait[\"waiting\"]\n  q -- yes --> done[\"completed\"]",
    ["library | holds data | jobs wait", "reserve | protects the mount path | disk fills completely", "monitoring | sees waiting jobs | missed backups"],
    ["Job waiting | cv show events | read the wait reason", "Usable space zero | cv show libraries | add a mount path",
     "Fills again | retention too long or growth | review policy and capacity"],
    "Adding space is the quick fix; also ask why it grew and whether old data should have aged off.",
    (see("run", "Start the backup", "Back up media01 and look at the job.", ["cv backup media01 Full", "cv jobs"], how="The job is waiting."),
     see("why", "Read the reason", "Read events and the library.", ["cv show events", "cv show libraries"], how="No free space above the reserve."),
     task("grow", "Add capacity", "Add 500 GB to DiskLib-01.",
          _is(lambda s: next(x for x in s["libraries"] if x["name"] == _LIB)["capacity_gb"] >= 2500, "DiskLib-01 has not grown."),
          [f"cv expand_library name={_LIB} add_gb=500"], ["cv expand_library name= add_gb="]),
     task("done", "Confirm it finished", "Check the jobs until the backup completes.",
          _is(lambda s: bool(_points(s, "media01")), "The job has not completed."), ["cv jobs", "cv points media01"], ["cv jobs refreshes their state."])),
    ("What does a 'waiting' job mean?",
     ["It failed", "It is held until a resource becomes available", "It finished", "It was deleted"], 1, "It resumes when the blocker clears."))


# =========================================================================== intermediate 2: older version, elsewhere
@world("storage-commvault-restore-an-older-version")
def _older_world(state):
    _commcell(state, [_client(51, "crm01"), _client(52, "crm-test")], [_sub(1, "crm01", "/var/lib/crm", "Files-14d")], [_policy("Files-14d", 14)])
    _saved_point(state, "crm01", "Files-14d", 901, 3)
    _saved_point(state, "crm01", "Files-14d", 902, 1)


OLDER = _cv(
    "commvault-restore-an-older-version", "intermediate", "Restore yesterday is wrong: go further back, to another server",
    "Choose a point from before a bad change and restore it to a test server so production is not overwritten.",
    "Each recovery point is a separate moment. A restore can go back to any of them and to a different machine.",
    "Taking an older edition from the shelf and reading it at another desk.",
    "Restoring the newest copy often restores the mistake as well.",
    ["point in time | which moment you restore", "out of place | to another server or path", "in place | over the original", "verification | checks the bytes"],
    "flowchart LR\n  old[\"3 days old: good\"] --> test[\"crm-test /restore\"]\n  new[\"1 day old: has the bad change\"]\n  prod[\"crm01 untouched\"]",
    ["point selection | picks the moment | the mistake comes back", "destination | protects production | live data is overwritten",
     "check | proves the content | false confidence"],
    ["Wrong data restored | cv points CLIENT | choose an older number", "Destination refused | cv clients | it must be a known client",
     "Production overwritten | restore was in place | always set the destination"],
    "Ask when the data was last known good, then pick the newest point before that time.",
    (see("points", "List the points", "See what exists for crm01.", ["cv points crm01"], how="Number 1 is newest (1 day old), 2 is 3 days old. The bad change was 2 days ago."),
     task("restore", "Restore the older one, elsewhere", "Restore the 3 day old point (rp-901) to crm-test under /restore.",
          _is(lambda s: any(j["recovery_point"] == "rp-901" and j.get("dest_client") == "crm-test" for j in _restores(s)),
              "No verified restore of rp-901 to crm-test."),
          ["cv run_restore client=crm01 recovery_point=rp-901 dest_client=crm-test dest_path=/restore"],
          ["cv run_restore client= recovery_point= dest_client= dest_path="]),
     see("untouched", "Confirm production was spared", "Read the jobs.", ["cv jobs", "cv show jobs"],
         how="The restore job shows dest_client crm-test and in_place false.")),
    ("The data was damaged two days ago. Which point do you restore?",
     ["The newest", "The newest one taken before the damage", "The oldest of all", "Any of them"], 1,
     "It loses the least while still being clean."))


# =========================================================================== advanced 1: second copy
@world("storage-commvault-restore-from-the-second-copy")
def _copy_world(state):
    _commcell(state, [_client(61, "erp01")], [_sub(1, "erp01", "/srv/erp", "Erp-30d")], [_policy("Erp-30d", 30)])
    state["aux_copies"] = [{"id": "ac1", "name": "Erp-to-Cloud", "source_policy": "Erp-30d", "dest_library": "CloudLib-S3", "status": "idle"}]
    _saved_point(state, "erp01", "Erp-30d", 911, 1)


COPY = _cv(
    "commvault-restore-from-the-second-copy", "advanced", "Make a second copy and restore from it",
    "Copy recovery points to cloud storage and prove a restore that does not depend on the disk library.",
    "An auxiliary copy duplicates backup data to another place. A restore can name which copy to read.",
    "A second set of keys kept at a neighbour's house.",
    "One copy in one place is lost with that place.",
    ["primary copy | first destination of a backup", "auxiliary copy | a duplicate elsewhere", "copy | which one a restore reads", "off site | a different location"],
    "flowchart LR\n  c[\"erp01\"] --> p[\"DiskLib-01\"] -->|aux copy| s[\"CloudLib-S3\"] --> r[\"restore\"]",
    ["primary | fast restores | no backup at all", "aux copy | survives loss of the primary | one disaster takes everything",
     "restore test | proves the copy | unknown until needed"],
    ["Restore from the copy refused | points not copied yet | run the aux copy", "Copy job fails | cv show events | check credentials and MediaAgent",
     "Copy lags | large backlog or slow link | schedule more often"],
    "Test restores from the second copy too; it is the one you will use on the worst day.",
    (see("early", "Is the copy there?", "Try to restore from the cloud copy before copying anything.",
         ["cv run_restore client=erp01 copy=CloudLib-S3"], how="Refused: nothing has been copied yet.", ok_codes=(1,)),
     task("copy", "Run the aux copy", "Run Erp-to-Cloud.",
          _is(lambda s: any("CloudLib-S3" in p["copies"] for p in _points(s, "erp01")), "The point has not been copied."),
          ["cv run_aux_copy name=Erp-to-Cloud"], ["cv run_aux_copy name="]),
     task("restore", "Restore from the copy", "Restore erp01 reading from CloudLib-S3.",
          _is(lambda s: any(j.get("copy") == "CloudLib-S3" for j in _restores(s)), "No verified restore from the cloud copy."),
          ["cv run_restore client=erp01 copy=CloudLib-S3", "cv jobs"], ["cv run_restore client= copy="])),
    ("Why keep an auxiliary copy?",
     ["It speeds up backups", "To recover if the primary copy is lost", "To save space", "It replaces schedules"], 1,
     "It protects the backup itself."))


# =========================================================================== advanced 2: MediaAgent outage
@world("storage-commvault-mediaagent-outage")
def _ma_world(state):
    from apps.vmware_sim import commvault_ops

    _commcell(state, [_client(71, "log01")], [_sub(1, "log01", "/var/log/app", "Files-14d")], [_policy("Files-14d", 14)])
    extra = commvault_ops.ensure(state)
    extra["ma"]["MA-01"]["services"] = "stopped"
    extra["library_paths"][_LIB] = {"accessible_from": ["MA-01", "MA-02"], "failover": False}
    commvault_ops.refresh(state)


AGENT = _cv(
    "commvault-mediaagent-outage", "advanced", "The MediaAgent is down and backups are queuing",
    "Find why jobs wait, let the library use its second data path, then repair the failed MediaAgent.",
    "A MediaAgent is the machine that moves data into a library. With two paths, one can take over if failover is allowed.",
    "Two loading docks, with a rule that lorries may only use the first.",
    "A redundant path that is not enabled gives no redundancy.",
    ["MediaAgent | moves backup data", "data path | route to a library", "failover | use another path automatically", "services | the software that must be running"],
    "flowchart LR\n  c[\"log01\"] --> m1[\"MA-01: stopped\"] -.-> lib\n  c --> m2[\"MA-02\"] --> lib[\"DiskLib-01\"]",
    ["MediaAgent | writes the data | jobs wait", "second path | covers an outage | single point of failure", "failover setting | allows the switch | the second path sits idle"],
    ["Jobs waiting | cv show events | read which agent is offline", "Agent offline | cv show media_agents | start its services",
     "Failover does nothing | path not shared | share the library with the other agent"],
    "After the incident, leave failover on and test it on purpose.",
    (see("run", "See the symptom", "Start a backup.", ["cv backup log01 Full", "cv show events", "cv show media_agents"], how="The job waits for MA-01."),
     task("failover", "Use the second path", "Enable data path failover on DiskLib-01 and let the job finish.",
          _is(lambda s: s["cvx"]["library_paths"][_LIB]["failover"] is True and bool(_points(s, "log01")), "The backup has not completed through the second path."),
          [f"cv library_failover library={_LIB} enabled=true", "cv jobs"], ["cv library_failover library= enabled=true", "Then cv jobs."]),
     task("repair", "Repair the agent", "Start the services on MA-01.",
          _is(lambda s: named(s["media_agents"], "MA-01").get("status") == "online", "MA-01 is still offline."),
          ["cv ma_services name=MA-01 op=start", "cv show media_agents"], ["cv ma_services name= op=start"])),
    ("What makes a second MediaAgent useful in an outage?",
     ["It exists", "It can reach the library and failover is enabled", "It is newer", "It has more memory"], 1,
     "Both the access and the setting are needed."))


# =========================================================================== production 1: before a change
@world("storage-commvault-backup-before-a-change")
def _change_world(state):
    _commcell(state, [_client(81, "app-a"), _client(82, "app-b")],
              [_sub(1, "app-a", "/opt/app", "Change-30d"), _sub(2, "app-b", "/opt/app", "Change-30d")], [_policy("Change-30d", 30, enabled=False)])


CHANGE = _cv(
    "commvault-backup-before-a-change", "production", "Prove you can go back before an upgrade",
    "Unblock the change backup policy, back up both application servers and restore-test one into a side path.",
    "Before a risky change you need a fresh recovery point for every server it touches, and evidence that it restores.",
    "Checking the rope holds before stepping over the edge.",
    "A rollback plan that relies on an untested or missing backup is not a plan.",
    ["change window | the approved time", "recovery point | where you roll back to", "restore test | a restore that changes nothing live", "evidence | job results kept with the change"],
    "flowchart LR\n  policy[\"enable policy\"] --> a[\"backup app-a\"] --> b[\"backup app-b\"] --> t[\"restore test\"] --> go[\"start the change\"]",
    ["policy | accepts the data | backups refused", "both servers | a consistent rollback | half a rollback", "restore test | evidence | hope"],
    ["Backup rejected | cv show storage_policies | the policy is disabled", "One server missing | cv points CLIENT | back it up",
     "Test overwrote live files | restore was in place | set dest_path"],
    "Record the job numbers in the change ticket and stop the change if any of this fails.",
    (see("try", "Try the backup", "The first attempt is rejected.", ["cv backup app-a Full"], how="The policy is disabled.", ok_codes=(1,)),
     task("enable", "Enable the policy", "Enable Change-30d.",
          _is(lambda s: named(s["storage_policies"], "Change-30d").get("enabled") is True, "Change-30d is still disabled."),
          ["cv enable_policy name=Change-30d"], ["cv enable_policy name="]),
     task("both", "Back up both", "Full backups of app-a and app-b.", _is(lambda s: bool(_points(s, "app-a")) and bool(_points(s, "app-b")),
          "Both servers need a recovery point."), ["cv backup app-a Full", "cv backup app-b Full", "cv jobs"], ["cv backup CLIENT Full, twice."]),
     task("test", "Restore test", "Restore app-a into /tmp/restore-test, not over itself.",
          _is(lambda s: any(j.get("dest_path") == "/tmp/restore-test" and not j.get("in_place") for j in _restores(s)),
              "No verified restore into /tmp/restore-test."),
          ["cv run_restore client=app-a dest_path=/tmp/restore-test", "cv jobs"], ["cv run_restore client= dest_path="])),
    ("Why test a restore before the change?",
     ["It is faster", "To know the rollback works before you need it", "To free space", "To disable the policy"], 1,
     "Finding a bad backup during a rollback is too late."), minutes=25)


# =========================================================================== production 2: replace a dead server
@world("storage-commvault-rebuild-a-dead-server")
def _dead_world(state):
    _commcell(state, [_client(91, "mail01", status="offline")], [_sub(1, "mail01", "/var/mail", "Mail-30d")], [_policy("Mail-30d", 30)])
    _saved_point(state, "mail01", "Mail-30d", 921, 1)


DEAD = _cv(
    "commvault-rebuild-a-dead-server", "production", "The mail server is gone: recover onto a new one",
    "Register the replacement, restore the dead server's data onto it and protect it from day one.",
    "Backups belong to the client they came from, but can be restored to any registered client.",
    "Moving into a new house with the boxes saved from the old one.",
    "Recovery is not finished until the replacement is itself protected.",
    ["replacement | the new server", "cross client restore | data of one client onto another", "subclient | what to protect on the new one", "schedule | keeps it protected"],
    "flowchart LR\n  dead[\"mail01: dead\"] -.-> rp[\"its recovery point\"] --> new[\"mail02\"] --> sub[\"subclient + schedule + backup\"]",
    ["registration | makes it a target | nowhere to restore to", "restore | brings data back | service stays down", "protection | covers the future | the next failure loses everything"],
    ["Restore refused | the target is offline or unknown | register it first", "No backup for new server | it has no subclient | create one",
     "Old client keeps alerting | still scheduled | retire it after sign-off"],
    "Keep the dead client's backups until the owner confirms the data on the new server.",
    (see("look", "Assess", "Check the client and its points.", ["cv clients", "cv points mail01"], how="mail01 is offline; one recovery point exists."),
     task("add", "Register the replacement", "Add client mail02.", _is(lambda s: bool(named(s["clients"], "mail02")), "mail02 is not registered."),
          ["cv add_client name=mail02 os=Linux"], ["cv add_client name= os=Linux"]),
     task("restore", "Restore onto it", "Restore mail01's data to mail02.",
          _is(lambda s: any(j.get("dest_client") == "mail02" for j in _restores(s)), "mail01's data has not been restored to mail02."),
          ["cv run_restore client=mail01 dest_client=mail02", "cv jobs"], ["cv run_restore client= dest_client="]),
     task("protect", "Protect the new server", "Create a subclient for /var/mail on mail02, a nightly schedule, and run a Full now.",
          _is(lambda s: bool(_points(s, "mail02")) and any(x["client"] == "mail02" for x in s["schedules"])
              and any(x["client"] == "mail02" and x["content"] == ["/var/mail"] for x in s["subclients"]),
              "mail02 needs a /var/mail subclient, a schedule and a recovery point."),
          ["""cv create_subclient client=mail02 policy=Mail-30d content='["/var/mail"]'""",
           'cv create_schedule name=Nightly-mail02 client=mail02 policy=Mail-30d type=Full cron="0 1 * * *"', "cv backup mail02 Full"],
          ["create_subclient, create_schedule, then cv backup.", """content='["/var/mail"]'"""])),
    ("When is the recovery complete?",
     ["When the data is copied", "When the service works and the new server is protected", "When the old one is deleted", "Never"], 1,
     "An unprotected replacement is the next incident."), minutes=25)


LESSONS = (FIRST, SCHEDULE, SPACE, OLDER, COPY, AGENT, CHANGE, DEAD)
ANSWER_ONLY = ()
