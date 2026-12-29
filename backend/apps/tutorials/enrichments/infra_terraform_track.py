"""Terraform track: depth beyond the four interactive lessons."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-terraform-workspaces": Entry(
        explain="""The lesson shows the mechanics of selecting a workspace. In production the harder question is how to make the wrong environment impossible to hit, because a workspace is only a pointer stored in the working directory (`.terraform/environment`). Nothing in the code under review says where an apply will land.

#### What actually changes on a switch

Only the state key. The backend, the credentials, the provider configuration and the code stay the same. Every difference between staging and production therefore has to come from somewhere keyed on the name, usually a map looked up with `terraform.workspace`, or a var-file the operator must remember to pass. The second is dangerous: staging workspace with production tfvars is a perfectly valid command.

#### Making it safer

- Derive per-environment values from `terraform.workspace` in one `locals` map, so an unknown name fails the lookup.
- In pipelines set `TF_WORKSPACE` per job instead of running `workspace select`.
- Save the plan and apply that file; a saved plan records the workspace it was made for.
- Separate credentials per environment where the risk justifies it, which in practice means separate directories or accounts.

Choose workspaces for near-identical, low-risk copies. Choose directories when production differs in shape, ownership or access.""",
        diagram="""working directory
  .terraform/environment = "staging"  --+
                                        v
backend key: env:/staging/app.tfstate   <-- only this changes
credentials, code, provider region      <-- identical for prod and staging
safety:  TF_WORKSPACE in CI  ->  saved plan  ->  approval naming the workspace""",
        example="""A release must reach staging, soak for a day and then reach production with the same code. The team puts sizes in one map so that no var-file has to be remembered.

```hcl
locals {
  env = {
    staging = { size = "t3.small", count = 1 }
    prod    = { size = "t3.large", count = 3 }
  }[terraform.workspace]
}
```

Planning in `default` now fails at once with an invalid index error instead of quietly building a third environment.

Illustrative output (not captured from a live system):

```bash
$ TF_WORKSPACE=staging terraform plan -out=staging.tfplan
Plan: 0 to add, 1 to change, 0 to destroy.
$ terraform workspace show
prod
```

The second command shows the trap: the environment variable applied only to that one command, while the directory is still on `prod`. Export it for the whole job, or select explicitly and verify.""",
        commands="""terraform workspace show                       # print this into every plan log
export TF_WORKSPACE=staging                    # overrides the selected workspace for this shell
terraform plan -out=staging.tfplan             # check the resource IDs belong to staging
terraform state list                           # confirm you see the environment you expect
terraform state show aws_instance.app          # tags and ID identify the environment
unset TF_WORKSPACE                             # so later commands are not surprised""",
        machine="terraform-workspaces",
        run=("terraform workspace list", "ls"),
        failures=(
            ("Error: Invalid index when planning in the default workspace", "terraform workspace show returns a name missing from the environment map", "Select or export a workspace that exists in the map"),
            ("Staging was built with production sizes", "Check which var-file the run passed against the selected workspace", "Derive sizes from the workspace name instead of passing a separate file"),
            ("The currently selected workspace does not exist", "TF_WORKSPACE or the local selection names a deleted workspace", "Unset the variable or select an existing workspace before continuing"),
            ("A release reached production while staging was intended", "Read the job log for the workspace and resource IDs in the plan", "Restore the previous version by planning and applying it to production, then pin the workspace in CI"),
        ),
        real="""Change records name the workspace, the commit and the plan summary. The approval step displays all three, so an approver can see that `0 to add, 1 to change` is for staging. After staging, monitoring is checked for error rate and latency before the production job is released. Teams that outgrow workspaces move each environment's state with `terraform state pull` and `push` into its own backend, verify a no-change plan, then delete the old workspace. Downstream tools use the same name: the environment tag drives Ansible inventory groups, alert routing and cost reports.""",
        quiz=(
            ("TF_WORKSPACE=staging is set before one command only. What does a following command use?", "The workspace selected in the directory", ("staging, because the setting persists", "Always default", "The most recently created workspace"), "A prefixed variable applies to that command alone."),
            ("Why derive sizes from terraform.workspace instead of a var-file argument?", "A mismatched file and workspace becomes impossible", ("It makes apply run faster", "It encrypts the values in state", "Var-files cannot be used with workspaces"), "One input cannot disagree with itself."),
            ("What differs between two workspaces at the backend?", "The state object key", ("The bucket region", "The access credentials", "The provider version"), "Credentials and code are unchanged."),
        ),
    ),
    "track-terraform-import-existing": Entry(
        explain="""Beyond a single bucket, adopting real estate is a small migration project. One "thing" in a console is often several resources in Terraform. In current AWS provider releases a bucket's versioning, encryption, lifecycle and public access block are separate resource types, each needing its own block and import. Until they are declared, Terraform neither manages nor reports them.

#### Two ways to import

The `terraform import` command writes state immediately, one object at a time, with no review. An `import` block (1.5 and later) is part of the plan: reviewers see what will be adopted and any change that comes with it, and `for_each` on import blocks (1.7 and later) handles many similar objects. `plan -generate-config-out=file.tf` drafts blocks for imports that have none; trim computed and default arguments before committing.

#### Order of work

1. Inventory the object and everything attached to it.
2. Write or generate configuration that matches reality, not the ideal.
3. Plan until there are no changes, apply the import.
4. Only then improve settings, in a second reviewed change.

Mixing adoption with improvement makes it impossible to tell which line in a plan is a mistake. Add `lifecycle { prevent_destroy = true }` to data-bearing resources while you work.""",
        diagram="""console-made bucket
  |- bucket            -> aws_s3_bucket
  |- versioning        -> aws_s3_bucket_versioning
  |- encryption        -> aws_s3_bucket_server_side_encryption_configuration
  +- public block      -> aws_s3_bucket_public_access_block
inventory -> config -> import (plan) -> "0 to change" -> THEN improve""",
        example="""Forty DNS records were created by hand over two years. Typing forty import commands is slow and unreviewed. A map drives both the resources and the imports; the Route 53 record import ID is zone ID, name and type joined with underscores.

```hcl
locals { records = { www = "192.0.2.10", api = "192.0.2.11" } }

import {
  for_each = local.records
  to       = aws_route53_record.a[each.key]
  id       = "${var.zone_id}_${each.key}.example.com_A"
}
resource "aws_route53_record" "a" {
  for_each = local.records
  zone_id  = var.zone_id
  name     = "${each.key}.example.com"
  type     = "A"
  ttl      = 300
  records  = [each.value]
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan
Plan: 2 to import, 0 to add, 1 to change, 0 to destroy.
```

The one change is a record whose real TTL is 60. The code is corrected to 60 so adoption alters nothing; raising it is a later decision.""",
        commands="""terraform plan -generate-config-out=generated.tf   # draft blocks for import statements
terraform plan                                     # target: N to import, 0 to change
terraform state list                               # confirm each address arrived once
terraform state show aws_s3_bucket.reports         # compare attributes with your block
terraform state rm aws_s3_bucket.reports           # undo a wrong import without deleting the object
aws s3api get-bucket-versioning --bucket acme-reports-prod   # settings that need their own resource""",
        machine="terraform-import-existing",
        run=("cat main.tf",),
        failures=(
            ("Error: Configuration for import target does not exist", "The import block's to address has no matching resource block", "Write the resource block or generate it with -generate-config-out"),
            ("The wrong object was imported into an address", "terraform state show reports a different ID", "Remove the address with state rm and import the correct ID"),
            ("Generated configuration fails validation with conflicting arguments", "Read the named arguments in generated.tf", "Delete the redundant or computed arguments by hand and plan again"),
            ("Two states now manage the same object", "Both state lists contain it and their plans overwrite each other", "Choose one owner and state rm the address from the other"),
        ),
        real="""Companies run adoption in waves: DNS, identity and data stores first, because losing those hurts most. Each wave is a pull request whose plan shows only imports, approved by the service owner. Afterwards console write access to those objects is reduced, or drift returns within weeks. Cloud inventory tools or tag reports supply the list of unmanaged resources, and the count trending to zero is the progress metric. Once managed, the objects join the same pipeline as everything else, including policy checks, which often reveal that the hand-made originals were never compliant.""",
        quiz=(
            ("Why adopt first and improve settings in a second change?", "So every difference in the import plan is a mistake to fix", ("Because import cannot run with any other change", "Because providers forbid updates for a day", "So the state file stays smaller"), "A clean baseline makes review possible."),
            ("What is the advantage of import blocks over terraform import?", "The adoption is visible and reviewable in a plan", ("They need no resource ID", "They never touch state", "They work without a provider"), "The command writes state immediately."),
            ("You imported the wrong bucket. What removes it safely from management?", "terraform state rm on that address", ("terraform destroy on that address", "Deleting the bucket in the console", "Deleting the lock file"), "state rm forgets the object and leaves it running."),
        ),
    ),
    "track-terraform-stale-lock": Entry(
        explain="""The lesson releases one dead lock. It is worth knowing why locks go stale and what can be wrong underneath, because the lock is often the smaller problem.

#### How a lock is left behind

Terraform releases the lock on success, on error and on a polite interrupt (one Ctrl+C, or SIGINT from CI). It cannot release it when the process is killed outright, the runner is reclaimed, the network drops at the end of a run or credentials expire mid-apply. So a stale lock is a symptom of an interrupted run.

#### What the interrupted run may have done

If it died during apply, some resources may exist in the cloud that never reached state. After unlocking, the plan may want to create them again and fail with an "already exists" error; those need importing. If state could not be written, Terraform saves `errored.tfstate` locally, which on a disposable runner is lost unless the job uploads it.

#### Deciding it is safe

Read `Who`, `Operation`, `Version` and `Created`. Find that job in CI and confirm it has finished and no process remains. A plan lock is less risky than an apply lock. Then `force-unlock` with the exact ID, which fails if the lock has since changed hands. Plan and read carefully before applying anything.""",
        diagram="""run starts -> lock written -> apply ...  X  runner killed
                                          |
                        lock stays    +   maybe: resources created but not in state
next run: "Error acquiring the state lock"
   check holder is dead -> force-unlock ID -> plan -> import orphans if needed -> apply""",
        example="""A release job hits its 60 minute CI timeout while creating a database, and the runner is destroyed. The next run fails on the lock. The on-call engineer confirms the job shows as cancelled, unlocks and plans. The plan wants to create the database, yet the console shows it exists: it was requested before the runner died.

Illustrative output (not captured from a live system):

```bash
$ terraform force-unlock 8f3c2a1e-5b7d-4c9a-a6e2-1d4b7f90c3aa
Do you really want to force-unlock?
  Enter a value: yes

Terraform state has been successfully unlocked!
$ terraform import aws_db_instance.main shop-prod
Import successful!
```

After the import the plan shows only an in-place update. The follow-up actions are a longer job timeout, a graceful cancel signal, and applying slow resources outside busy release windows.""",
        commands="""terraform plan                              # prints the lock ID, Who, Operation and Created
terraform plan -lock-timeout=10m            # wait out a run that is still alive
terraform force-unlock LOCK_ID              # exact ID from the error
terraform state pull > before-fix.tfstate   # backup before importing or editing
terraform plan                              # look for creates of things that already exist
aws dynamodb scan --table-name tf-locks     # older S3 setups: see the lock item directly""",
        failures=(
            ("force-unlock reports that the lock ID does not match", "Run plan again and read the current ID and holder", "Investigate the new holder because another run has taken the lock"),
            ("Apply fails with an already exists error after unlocking", "Compare the cloud console with terraform state list", "Import the object the interrupted run created, then plan again"),
            ("Error refreshing state: state data in S3 does not have the expected content", "The DynamoDB digest entry disagrees with the state object", "Restore the matching state version, or correct the digest item after verifying the object"),
            ("Locks are left behind after most cancelled pipeline jobs", "Check whether CI kills the process without a grace period", "Send an interrupt first and allow time for Terraform to stop cleanly"),
        ),
        real="""The runbook says who may force-unlock and what evidence goes in the ticket: lock ID, holder, proof the job is dead and the plan taken afterwards. Pipelines serialise per state, set generous timeouts and upload `errored.tfstate` as a protected artifact. Alerting on locks older than the longest normal apply finds problems before the next release does. Where the same team also runs Ansible or a deployment tool after Terraform, a half-finished apply means those later steps did not run, so the pipeline is re-run from the start rather than patched by hand.""",
        quiz=(
            ("After unlocking a killed apply, what must you check first?", "A fresh plan for resources created but missing from state", ("That the provider versions were upgraded", "That the workspace was deleted", "That the state serial was reset to zero"), "The interrupted run may have left orphans."),
            ("Which interruption normally still releases the lock?", "A single interrupt signal", ("A forced process kill", "The runner being destroyed", "A power failure"), "Terraform can clean up after a polite stop."),
            ("Why does force-unlock require the lock ID?", "So you release only the lock you examined", ("To decrypt the state file", "To select the workspace", "To authenticate with the cloud"), "A new holder would have a different ID."),
        ),
    ),
    "track-terraform-hand-off-ownership": Entry(
        explain="""Moving a resource between states is two operations with a gap between them: one side forgets, the other adopts. During the gap nobody manages the object, and if you do them in the wrong order both manage it, which is worse.

#### Forgetting

`terraform state rm ADDRESS` edits one state immediately. A `removed` block (1.7 and later) does it through the plan, so it is reviewed and applied by the pipeline:

```hcl
removed {
  from = aws_sqs_queue.billing_events
  lifecycle { destroy = false }
}
```

The resource block must be deleted at the same time. With `destroy = true`, or with no `removed` block and the code simply deleted, the queue is destroyed.

#### Adopting

The receiving team declares the resource with the same arguments and imports it by ID (an SQS queue imports by its URL). Their plan should show the import and nothing else.

#### Dependencies

References inside your own code break when the block goes. Replace them with a data source that looks up the queue, or with a value the new owner publishes. Also check IAM policies, alarms and dashboards defined beside the queue: decide for each which side owns it.""",
        diagram="""team A state: queue, policy, alarm          team B state: (nothing)
        | removed { destroy = false }
        v                                          | import { id = queue URL }
team A state: policy?                              v
        | data "aws_sqs_queue" for references   team B state: queue
                     real queue keeps running the whole time""",
        example="""The billing queue moves to the payments team while messages keep flowing. The order agreed in the ticket: freeze changes on both repositories, team A merges the removal, team B merges the import, both run a plan, then unfreeze. Team A's producer role still needs to send, so it looks the queue up instead of owning it.

```hcl
data "aws_sqs_queue" "billing" {
  name = "billing-events"
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan
 # aws_sqs_queue.billing_events will no longer be managed by Terraform, but will not be destroyed

Plan: 0 to add, 0 to change, 0 to destroy.
```

The IAM policy that referenced `aws_sqs_queue.billing_events.arn` now references `data.aws_sqs_queue.billing.arn`. The values are identical, so the policy does not change, which is the reviewer's confirmation that the refactor is safe.""",
        commands="""terraform state list                                   # exact address before touching it
terraform state show aws_sqs_queue.billing_events      # record the URL and ARN for the new owner
terraform state pull > before-handoff.tfstate          # recovery copy, contains secrets
terraform state rm -dry-run aws_sqs_queue.billing_events   # see what would be removed
terraform plan                                         # must show 0 to destroy
aws sqs get-queue-url --queue-name billing-events      # import ID for the receiving side""",
        machine="terraform-hand-off-ownership",
        run=("terraform state list", "terraform plan"),
        failures=(
            ("Plan shows the queue will be destroyed", "The code was removed while the address is still in state", "Add a removed block with destroy = false or state rm it before applying"),
            ("Error: Removed resource still exists", "A removed block and the resource block for it are both present", "Delete the old resource block and keep only the removed block"),
            ("Reference to undeclared resource after the hand-off", "Other blocks still use the old resource's attributes", "Look the queue up with a data source and reference that"),
            ("The new owner's plan wants to create the queue", "Their state has no import for the existing queue", "Import by queue URL and match the arguments before applying"),
        ),
        real="""Ownership changes are written down: the ticket lists the resources, both repositories, the order, and who confirms each no-destroy plan. Data-bearing resources carry `prevent_destroy` so a mistake fails the plan. After the move the owner tag changes, which re-routes alerts, cost and on-call pages to the new team; forgetting the tag is the usual loose end. The same technique is used when splitting one large state into several, or when moving a service from a legacy repository to a platform module.""",
        quiz=(
            ("What happens if you delete only the resource block and apply?", "Terraform destroys the real queue", ("Terraform forgets it and keeps it", "Terraform imports it elsewhere", "Nothing, because state is ignored"), "An address in state with no code is planned for destroy."),
            ("Why must only one state manage a resource?", "Two states would overwrite or destroy each other's settings", ("The provider refuses a second import", "State files cannot exceed one owner tag", "Locking would be disabled"), "Terraform does not detect the duplicate for you."),
            ("What does a removed block add over state rm?", "The change goes through review and the pipeline", ("It deletes the object more safely", "It imports into the other state", "It backs up the queue messages"), "state rm changes state immediately from a terminal."),
        ),
    ),
}
