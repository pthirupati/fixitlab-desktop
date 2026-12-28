"""Terraform: workspaces, a stale state lock and adopting an existing resource."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .util import engine_task, no_setup

_CWD = "/root/infra"
_LOCK = "8f3c2a1e-5b7d-4c9a-a6e2-1d4b7f90c3aa"

# =========================================================================== 1: workspaces
WORKSPACES = Lesson(
    slug="terraform-workspaces", tech="Terraform", title="Roll out to staging, not production", level="beginner", minutes=15,
    summary="Find which workspace you are in, switch, read the plan and apply only to staging.",
    simple="Terraform records what it built in a state file. A workspace is a separate state for the same code.",
    analogy="The same floor plan used for two buildings, each with its own logbook.",
    why="Applying to the wrong environment is one of the most common and most expensive Terraform mistakes.",
    words=(("plan", "the list of changes Terraform intends to make"), ("apply", "make those changes"),
           ("state", "Terraform's record of real resources"), ("workspace", "a named, separate state")),
    diagram="flowchart LR\n  code[\"*.tf\"] --> tf[\"terraform\"]\n  tf --> prod[\"state: prod\"]\n  tf --> stg[\"state: staging\"]\n  stg --> cloud[\"staging instance\"]",
    parts=(("workspace", "selects which state is used", "changes land in another environment"),
           ("plan", "shows the effect before it happens", "surprises are found after the damage"),
           ("state", "maps code to real resources", "Terraform tries to create everything again")),
    failures=(("Plan shows the wrong resources", "terraform workspace show", "select the intended workspace"),
              ("Unexpected destroy", "read every line of the plan", "stop and find why before applying"),
              ("Workspace does not exist", "terraform workspace list", "select an existing one or create it")),
    real_world="Pipelines print the workspace in the plan stage and require an approval that quotes it.",
    setup=no_setup, cwd=_CWD, consoles=(("terraform", "terraform-workspace-wrong"),),
    steps=(
        run("where", "Where are you?", "List the workspaces and look at the files.", ["terraform workspace list", "ls"],
            [r"terraform\s+workspace\s+list", r"ls\b"], how="The star marks the selected workspace."),
        task("select", "Switch to staging", "Select the staging workspace.", engine_task("terraform", "in-staging"),
             ["terraform workspace select staging"], ["terraform workspace select NAME"]),
        run("plan", "Read the plan", "Plan in staging before changing anything.", ["terraform plan"], [r"terraform\s+plan\b"],
            how="Check which resource changes and that nothing is destroyed."),
        task("apply", "Apply to staging", "Apply the release to staging and leave production alone.",
             engine_task("terraform", "staging-v28", "converged"), ["terraform apply -auto-approve"],
             ["Stay in the staging workspace.", "terraform apply -auto-approve"]),
        quiz("quiz", "Check your understanding", "What does a workspace separate?",
             ["The source code", "The state", "The cloud account", "The provider version"], 1,
             "The code is shared; only the record of built resources differs."),
    ),
)

# =========================================================================== 2: stale lock
STALE_LOCK = Lesson(
    slug="terraform-stale-lock", tech="Terraform", title="The state is locked by a dead job", level="advanced", minutes=15,
    summary="Read the lock error, release exactly that lock and ship the pending change.",
    simple="Before writing state, Terraform takes a lock so that two runs cannot overwrite each other. "
           "A job that dies can leave the lock behind.",
    analogy="A meeting room marked occupied after everyone has left.",
    why="Removing a live lock can corrupt state, so you have to know who holds it before you remove it.",
    words=(("lock", "a record that a run is writing state"), ("lock ID", "identifies one particular lock"),
           ("force-unlock", "remove a lock by its ID")),
    diagram="sequenceDiagram\n  participant J as CI job\n  participant L as lock table\n  participant Y as you\n  J->>L: take lock\n  Note over J: job dies\n  Y->>L: plan (refused)\n  Y->>L: force-unlock ID",
    parts=(("lock table", "allows one writer at a time", "two runs overwrite each other"),
           ("lock ID", "names the lock to remove", "you cannot release it safely")),
    failures=(("Error acquiring the state lock", "read Who and Created in the error", "confirm the holder is gone before unlocking"),
              ("The holder is still running", "check the pipeline", "wait, or use -lock-timeout"),
              ("-lock=false used to get past it", "none", "never: it hides the problem and risks the state")),
    real_world="Record the lock ID, holder and evidence that the job is dead in the incident ticket.",
    setup=no_setup, cwd=_CWD, consoles=(("terraform", "terraform-backend-lock-stuck"),),
    steps=(
        run("blocked", "See the error", "Run a plan and read the lock details.", ["terraform plan"], [r"terraform\s+plan\b"], ok_codes=(1,),
            how="The error gives the lock ID, who took it and when. This job has been gone for six hours."),
        task("unlock", "Release that lock", "Remove exactly the lock named in the error.", engine_task("terraform", "unlocked"),
             [f"terraform force-unlock -force {_LOCK}"], ["terraform force-unlock -force LOCK_ID", "Copy the ID from the plan error."]),
        task("ship", "Ship the change", "Plan again and apply the pending retention change with a normal, locked apply.",
             engine_task("terraform", "applied", "converged"), ["terraform plan", "terraform apply -auto-approve"],
             ["Plan first, then apply."]),
        quiz("quiz", "Check your understanding", "When is force-unlock safe?",
             ["Whenever a plan fails", "Only when the process holding the lock is confirmed to be gone", "Before every apply", "Never"], 1,
             "A lock held by a running apply is doing its job."),
    ),
)

# =========================================================================== 3: import
IMPORT = Lesson(
    slug="terraform-import-existing", tech="Terraform", title="Adopt a resource that already exists", level="intermediate", minutes=15,
    summary="Bring a hand-made bucket under Terraform without recreating it.",
    simple="Terraform only manages what is in its state. Import records an existing object there.",
    analogy="Adding an existing piece of furniture to the inventory list instead of buying another one.",
    why="Most estates have resources that were created in a console before anyone wrote code for them.",
    words=(("import", "record an existing object in state"), ("address", "the name of a resource in code"), ("drift", "reality differs from code")),
    diagram="flowchart LR\n  bucket[\"existing bucket\"] -->|terraform import| state[\"state\"]\n  code[\"main.tf\"] -->|plan compares| state",
    parts=(("resource block", "describes the desired object", "there is nothing to import into"),
           ("state entry", "links the block to the real object", "apply tries to create it again"),
           ("plan", "shows remaining differences", "unplanned changes are applied")),
    failures=(("BucketAlreadyOwnedByYou", "the object exists but is not in state", "terraform import"),
              ("Plan wants to replace after import", "compare arguments with reality", "make the code match before applying"),
              ("Resource already managed", "terraform state list", "do not import it twice")),
    real_world="A clean plan after import is the evidence that the code now describes the real system.",
    setup=no_setup, cwd=_CWD, consoles=(("terraform", "terraform-import-drift"),),
    steps=(
        run("read", "Read the code", "Look at what the code wants.", ["cat main.tf"], [r"cat\s+\S*main\.tf"],
            how="The bucket is described, but Terraform has not been told it already exists."),
        task("adopt", "Import the bucket", "Record the bucket acme-reports-prod under aws_s3_bucket.reports.", engine_task("terraform", "adopted"),
             ["terraform import aws_s3_bucket.reports acme-reports-prod"], ["terraform import ADDRESS ID"]),
        run("plan", "What still differs?", "Plan and read the remaining change.", ["terraform plan"], [r"terraform\s+plan\b"],
            how="An in-place update is expected. A destroy or replace would be a reason to stop."),
        task("apply", "Converge", "Apply the remaining change.", engine_task("terraform", "tag-applied", "converged"),
             ["terraform apply -auto-approve"], ["terraform apply"]),
        quiz("quiz", "Check your understanding", "What does terraform import create in the cloud?",
             ["A copy of the resource", "Nothing; it only writes state", "A new bucket", "A backup"], 1,
             "Import changes Terraform's record, not the resource."),
    ),
)

LESSONS = (WORKSPACES, IMPORT, STALE_LOCK)
