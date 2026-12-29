"""Terraform and IaC: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "terraform-iac-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-hcl-syntax-and-state-basics": Entry(
        explain="""Terraform is a declarative tool. You describe the objects that should exist in HCL, and Terraform works out the API calls that take you from what exists to what you described. HCL has a small grammar: **blocks** (`resource "type" "name" { ... }`), **arguments** (`key = value`) and **expressions** (references, functions, conditionals, `for`). All `.tf` files in one directory form one module; file names and the order of blocks do not matter.

#### From code to change

1. `terraform init` downloads providers and modules and configures the backend.
2. `terraform plan` reads state, asks the providers for the current attributes of each tracked object, builds a dependency graph from your references and compares.
3. `terraform apply` walks the graph, creating independent objects in parallel (10 at a time unless `-parallelism` says otherwise).

#### Why state exists

State is a JSON document that maps each address such as `aws_instance.web` to a real object ID and its last known attributes. Without it Terraform could not tell "create" from "already made", or know what to delete when you remove a block. It carries a `serial` that rises on each write and a `lineage` that stops you overwriting one state with an unrelated one.

The trade-off: state is now critical data. It can hold passwords and keys in plain text even when the variable is marked sensitive, so protect it like a secret store. Never edit it by hand; use `terraform state` subcommands, `moved` blocks and `import`.""",
        diagram="""*.tf files (desired)          state (what Terraform manages)          real API
      |                                  |                                  |
      +------------> plan <--------------+------ refresh: read objects <----+
                       |
              +  create   ~  update   -/+  replace   -  destroy
                       |
                     apply ----------------> API calls ----> state written (serial + 1)""",
        example="""**A rename that is not a rebuild.** A team renames `aws_instance.web` to `aws_instance.frontend` for readability. The plan shows one to add and one to destroy, because the address is the identity Terraform tracks. A `moved` block records the rename in code, so every environment that runs it gets the same harmless result. `terraform state mv` also works, but it changes only the one state you run it against and leaves no trace in review.

```hcl
moved {
  from = aws_instance.web
  to   = aws_instance.frontend
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan
  # aws_instance.web has moved to aws_instance.frontend
    resource "aws_instance" "frontend" {
        id = "i-0abc123def4567890"
    }

Plan: 0 to add, 0 to change, 0 to destroy.
```

The decision rule: read the summary line first, then every line marked `-` or `-/+`. A replacement shows `# forces replacement` beside the argument that caused it.""",
        commands="""terraform fmt -check -recursive      # non-zero exit means files are not canonically formatted
terraform validate                   # syntax and type errors, needs init first
terraform plan -out=tfplan           # read the summary and every destroy or replace line
terraform apply tfplan               # applies exactly the saved plan
terraform state list                 # every address this state manages
terraform state show aws_instance.web   # recorded attributes of one object""",
        failures=(
            ("Error: Reference to undeclared resource", "Read the file and line in the message and search for the block with that type and name", "Declare the missing block or correct the type and name in the reference"),
            ("Error: Cycle: followed by a list of resource addresses", "Follow the listed addresses; two blocks reference each other", "Break the loop by moving one side into a separate rule or attachment resource"),
            ("A rename in code plans a destroy and a create", "Compare the old and new addresses in the plan", "Add a moved block from the old address to the new one"),
            ("Terraform wants to create everything that already exists", "terraform state list is empty; check the backend configuration and working directory", "Point back at the correct backend and state before applying anything"),
        ),
        real="""A company keeps HCL in Git and treats a merged pull request as the change record: the plan is attached to the review and CI applies it. State lives in an encrypted, versioned remote backend, never in the repository; `.gitignore` covers `*.tfstate*` and `.terraform/`, while `.terraform.lock.hcl` is committed so everyone gets the same provider builds. At scale the common problem is one enormous state: plans take many minutes and a small mistake can touch everything, so teams split it by layer (network, platform, application). Terraform creates the servers, Ansible or cloud-init configures them, and monitoring picks them up from the tags Terraform set.""",
        quiz=(
            ("What does Terraform state record?", "The mapping from resource addresses to real object IDs and attributes", ("A copy of every .tf file that was ever applied to the account", "A log of each API call made by the provider during apply", "The permissions of every user allowed to run a plan"), "That mapping is how Terraform knows what it already manages."),
            ("How does Terraform decide the order in which to create resources?", "From the dependency graph built out of references", ("From the alphabetical order of the file names", "From the order the blocks appear in main.tf", "From the order providers are listed"), "A reference to another resource creates an edge in the graph."),
            ("Is a value marked sensitive protected inside the state file?", "No, it is redacted in output but stored in state", ("Yes, it is encrypted with the provider credentials", "Yes, it is never written to state at all", "Only when the backend is local"), "Protect and encrypt the state itself."),
        ),
    ),
    _P + "02-providers-resources-and-data-sources": Entry(
        explain="""Terraform core knows nothing about any cloud. A **provider** is a separate plugin binary that core talks to over gRPC; it declares resource types and data sources and translates them into API calls. A **resource** is something Terraform creates, updates and deletes. A **data source** only reads something that exists, such as the newest approved image or a VPC owned by another team.

#### Pinning and configuration

`required_providers` names each provider's source and version constraint. `~> 5.40` allows 5.40 and later 5.x, but not 6.0. `terraform init` records the chosen version and checksums in `.terraform.lock.hcl`; `init -upgrade` moves it. A `provider` block sets region and credentials, and `alias` gives a second configuration for another region or account.

#### Meta-arguments that change behaviour

`count` creates numbered copies, so removing the first item renumbers the rest and can replace them. `for_each` keys instances by map key or set value, so removal touches only that key. `depends_on` expresses an order that no reference shows. `lifecycle` offers `create_before_destroy`, `prevent_destroy`, `ignore_changes` and `replace_triggered_by`.

#### When data is read

A data source is read during plan when its arguments are already known. If it depends on something not yet created, the read is deferred to apply and its values show as `(known after apply)`, which can cascade into unexpected replacements.""",
        diagram="""terraform core
   |  gRPC
   +--> provider "aws" (default, us-east-1) ----> AWS API
   +--> provider "aws" alias "dr" (us-west-2) --> AWS API

data "aws_ami" "base"   --read-->  existing image (not managed)
        | id
        v
resource "aws_instance" "web" ["a"] ["b"]   --create/update/delete-->  managed objects""",
        example="""**count bites back.** Three subnets are built with `count` over `["a","b","c"]`. Someone removes `"a"`. Index 0 now means `b` and index 1 means `c`, so the plan replaces two subnets and destroys the third, including everything inside them that cannot move. With `for_each`, only the subnet keyed `a` is destroyed.

```hcl
resource "aws_subnet" "app" {
  for_each          = { a = "10.0.1.0/24", b = "10.0.2.0/24", c = "10.0.3.0/24" }
  vpc_id            = data.aws_vpc.main.id
  availability_zone = "us-east-1${each.key}"
  cidr_block        = each.value
}
```

To convert existing state, add one `moved` block per instance, for example from `aws_subnet.app[0]` to `aws_subnet.app["a"]`.

Illustrative output (not captured from a live system):

```bash
$ terraform state list
data.aws_vpc.main
aws_subnet.app["a"]
aws_subnet.app["b"]
aws_subnet.app["c"]
```""",
        commands="""terraform init                       # note the provider versions it selects
terraform providers                  # which modules require which providers
terraform providers lock -platform=linux_amd64 -platform=darwin_arm64   # checksums for CI and laptops
terraform providers schema -json     # every argument and attribute of each resource type
terraform plan -replace='aws_instance.web["a"]'   # force one object to be rebuilt
terraform console                    # evaluate data source and resource expressions interactively""",
        failures=(
            ("Error: Failed to query available provider packages", "Check the source address, the constraint and network or mirror access to the registry", "Correct the provider source or constraint, or configure an internal provider mirror"),
            ("Error: Inconsistent dependency lock file", "Compare the constraint in code with the version in .terraform.lock.hcl", "Run terraform init -upgrade and commit the updated lock file"),
            ("Error: Invalid for_each argument", "The message says the keys depend on values known only after apply", "Key the map on values written in configuration and keep unknown IDs in the values"),
            ("A plan replaces several instances after removing one list item", "Addresses end in numeric indexes such as [0] and [1]", "Switch from count to for_each and add moved blocks for existing instances"),
        ),
        real="""Platform teams pin provider versions centrally and upgrade them on purpose: a bot opens a pull request that changes the constraint and lock file, CI runs a plan for every workspace, and any unexpected diff blocks the merge. Major provider releases rename or remove arguments, so their upgrade guides are read first. Provider credentials come from the runner's identity, such as OIDC federation from the CI system to a cloud role, rather than static keys in the provider block. Data sources are the seams between teams: the network team creates the VPC, application states look it up by tag, and a tag rename breaks every consumer, so tags become part of the interface.""",
        quiz=(
            ("What is the difference between a resource and a data source?", "A resource is managed; a data source is only read", ("A resource is remote; a data source is a local file", "A resource needs state; a data source needs a backend", "A resource runs at plan; a data source runs at init"), "Removing a data source never deletes anything."),
            ("Why is for_each usually safer than count for similar objects?", "Instances are keyed by name, so removing one leaves the others", ("It creates the instances one after another instead of in parallel", "It skips the refresh step for every instance after the first", "It stores the instances outside the state file"), "count identifies instances by position."),
            ("Which file records the exact provider versions and checksums selected?", ".terraform.lock.hcl", ("terraform.tfstate", "terraform.tfvars", "versions.tf"), "Commit it so every run uses the same builds."),
        ),
    ),
    _P + "03-variables-outputs-and-locals": Entry(
        explain="""These three blocks are a module's interface and its private working. **Input variables** are parameters, **outputs** are return values, and **locals** are named expressions computed once and reused. A caller can set a variable but cannot reach a local.

#### Types and validation

Give every variable a `type`: `string`, `number`, `bool`, `list(...)`, `set(...)`, `map(...)`, `object({...})`. In object types `optional(type, default)` (1.3 and later) lets callers omit fields. A `validation` block rejects bad input at plan time with your own message, long before an API rejects it halfway through an apply.

#### Where values come from

Later sources override earlier ones: the `default`, then `TF_VAR_name` environment variables, then `terraform.tfvars`, then `terraform.tfvars.json`, then `*.auto.tfvars` in lexical order, then `-var` and `-var-file` in the order given on the command line.

#### Secrets

`sensitive = true` hides a value in plan and apply output; it is still written to state and saved plan files. An output built from a sensitive value must itself be marked sensitive. Newer releases add ephemeral values (1.10 and later) that are not persisted, where the provider supports them. The better design is to let resources generate or fetch secrets from a secret manager and pass around only their identifiers.

Design trade-off: every variable is a promise you must keep. Expose what callers really need to change, and keep the rest as locals.""",
        diagram="""default < TF_VAR_x < terraform.tfvars < *.auto.tfvars < -var / -var-file
                                   |
                                   v
                 variable "env" (type + validation)
                                   |
                 locals { name = "${var.env}-web", tags = {...} }
                                   |
                 resources  --->  output "url"  --->  caller or terraform output""",
        example="""A pipeline must produce identical shapes in three environments. Only size and count differ, so they become one typed object with validation, and naming stays in locals where nobody can override it.

```hcl
variable "env" {
  type = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.env)
    error_message = "env must be dev, staging or prod."
  }
}
locals {
  name = "web-${var.env}"
}
output "name" {
  value = local.name
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan -var env=production
Error: Invalid value for variable

env must be dev, staging or prod.
$ terraform apply -var env=staging -auto-approve
Apply complete! Resources: 0 added, 0 changed, 0 destroyed.

Outputs:

name = "web-staging"
```

A scripted consumer then reads `terraform output -raw name`, which prints the value without quotes.""",
        commands="""terraform plan -var-file=prod.tfvars       # explicit is safer than auto-loaded files in pipelines
TF_VAR_env=staging terraform plan          # environment variable form, handy in CI
terraform output                           # sensitive values show as <sensitive>
terraform output -raw name                 # one plain string for scripts
terraform output -json                     # machine readable and includes sensitive values: guard the log
echo 'local.name' | terraform console      # evaluate an expression against current config""",
        failures=(
            ("Error: No value for required variable", "Check which tfvars file or TF_VAR_ variable the run was meant to load", "Pass the file with -var-file or export the TF_VAR_ variable in the job"),
            ("Error: Output refers to sensitive values", "Find the sensitive variable or attribute the output is built from", "Mark the output sensitive or output only a non-secret identifier"),
            ("A value in tfvars seems to be ignored", "Look for a later source: *.auto.tfvars, -var or -var-file", "Remove the overriding source so each value has one place of definition"),
            ("Error: Invalid value for input variable about a type", "Compare the value given with the declared object or list type", "Correct the value's shape or declare the missing fields as optional"),
        ),
        real="""Teams keep one tfvars file per environment under review, so a change to production sizing is visible in a diff. Secrets do not go in those files: the CI system injects short-lived credentials, and databases take passwords from Vault or a cloud secret manager that applications read at runtime. Outputs are the contract to the next tool: an Ansible inventory, a Helm values file or a DNS automation consumes `terraform output -json`. Renaming or removing an output is a breaking change for those consumers, so module owners version it and announce it. Debug logs (`TF_LOG=DEBUG`) and plan JSON can expose values, so their retention and access are controlled.""",
        quiz=(
            ("A variable has a default, a value in terraform.tfvars and a -var flag. Which wins?", "The -var flag", ("The terraform.tfvars value", "The default in the variable block", "Terraform stops with a conflict"), "Command line values are applied last."),
            ("What does sensitive = true on a variable do?", "Redacts the value in CLI output", ("Encrypts the value inside state", "Prevents the value being written to any file", "Restricts which users may set it"), "The value is still stored in state."),
            ("When should a value be a local rather than a variable?", "When it is derived and callers should not override it", ("When it differs in every environment and is supplied by CI", "When another module must read it after apply", "When it is a password typed by the operator"), "Locals are private to the module."),
        ),
    ),
    _P + "04-modules-and-composition": Entry(
        explain="""A module is any directory of `.tf` files. The directory you run in is the root module; a `module` block calls a child and passes it variables, and the child returns outputs. That is the whole mechanism, and it is enough to build a platform from reusable parts.

#### Sources and versions

A source can be a local path (`./modules/vpc`), a Git URL (pin with `?ref=v2.1.0`) or a registry address such as `org/network/aws`. Only registry sources accept a `version` argument. `terraform init` installs modules under `.terraform/modules`.

#### Composition over nesting

Prefer a flat root that wires small modules together: the network module outputs subnet IDs, the root passes them into the service module. Deeply nested modules hide what will be created and force every new option to be threaded through each layer. A module that only wraps one resource adds indirection without value; a module should encode a decision, for example "our buckets are private, encrypted and logged".

#### Providers and refactoring

Child modules should not contain `provider` blocks; the root configures providers and passes aliases with `providers = { aws.dr = aws.west }`. A module with its own provider block cannot be used with `count` or `for_each`. When you move resources into a module their address changes to `module.net.aws_vpc.this`, so add `moved` blocks to avoid replacement.""",
        diagram="""root module (environments/prod)
   |-- module "network"  --> outputs: vpc_id, private_subnet_ids
   |                                        |
   |-- module "database" <------------------+   outputs: endpoint
   |                                        |                |
   +-- module "service"  <------------------+----------------+
          providers, backend and environment values live only in the root""",
        example="""Two teams have copied the same 200 lines of load balancer code and they have drifted: one forgot access logs. The fix is a module with a narrow interface (name, subnet IDs, certificate ARN, target port) in which logging and the TLS policy are not options. Existing production objects are moved in code, not rebuilt.

```hcl
module "lb" {
  source      = "./modules/public-lb"
  name        = "shop-prod"
  subnet_ids  = module.network.public_subnet_ids
  target_port = 8080
}

moved {
  from = aws_lb.shop
  to   = module.lb.aws_lb.this
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan
  # aws_lb.shop has moved to module.lb.aws_lb.this

Plan: 0 to add, 1 to change, 0 to destroy.
```

The one change is access logging being switched on, which is exactly the gap the review wanted closed.""",
        commands="""terraform init                        # installs or re-reads modules after a source change
terraform init -upgrade               # pick up a newer version within the constraint
terraform get                         # fetch modules only
terraform state list module.lb        # everything one module instance manages
terraform plan -target=module.network # emergency or bootstrap use only; finish with a full plan
terraform graph                       # dependency graph in DOT form""",
        failures=(
            ("Error: Module not installed", "A module block was added or its source changed since the last init", "Run terraform init before planning"),
            ("Error: Unsupported argument on a module block", "Compare the argument with the variables the pinned module version declares", "Pin the version that has the variable or remove the argument"),
            ("Moving code into a module plans destroy and create", "The plan shows old addresses destroyed and module addresses created", "Add moved blocks mapping each old address to its module address"),
            ("A module with its own provider block rejects for_each", "The error says the module contains local provider configuration", "Remove provider blocks from the child and pass providers from the root"),
        ),
        real="""Module owners work like library maintainers: semantic version tags, a changelog, an example directory and automated tests, with consumers pinned and upgraded deliberately. Breaking changes ship as a new major version with `moved` blocks included so callers do not rebuild. The failure at scale is the all-purpose module with sixty variables that nobody can reason about; splitting it by use case ages better. Modules also carry organisation policy into other tools: the server module sets the tags Ansible's dynamic inventory groups on, registers the monitoring target Prometheus discovers, and attaches the instance role that lets the workload read its secrets.""",
        quiz=(
            ("Which module source accepts the version argument?", "A registry address", ("A local path", "A Git URL", "A directory on a file share"), "Git sources are pinned with a ref query instead."),
            ("How does one child module consume a value created by another?", "The first outputs it and the root passes it to the second", ("The second reads the first module's resources directly", "Both declare a shared local with the same name", "The second imports the value from the first at init"), "Modules are isolated; values flow through the parent."),
            ("Where should provider configuration live?", "In the root module", ("In every child module that uses the provider", "In the module registry settings", "In the state backend"), "Child modules inherit or receive providers."),
        ),
    ),
    _P + "05-remote-state-and-locking": Entry(
        explain="""Local state works for one person on one laptop. A team needs three things: everyone reads the same state, two runs cannot write at once, and a damaged state can be recovered. A **backend** provides them.

#### How a locked run works

Before plan or apply, Terraform writes a lock record. If one exists, the run fails at once, or waits if you pass `-lock-timeout`. It then reads state, does the work, writes the new state with a higher serial and releases the lock.

#### Common backends

S3 stores the object and, since Terraform 1.10 (stable in 1.11), can lock with a lock file beside it (`use_lockfile = true`); the older DynamoDB table method is deprecated. Azure Storage uses a blob lease, Google Cloud Storage uses a lock object, and HCP Terraform manages state, locking and history as a service.

#### Protection

Turn on bucket versioning so any earlier state can be restored, encrypt it, block public access and limit who can read it, because state holds secrets. The bucket itself has to exist first: create it in a small bootstrap configuration or by hand, not in the state it will store.

Splitting state limits damage and speeds up plans. To share values across states, publish them deliberately (parameter store, DNS, tags) or use `terraform_remote_state`, knowing that it requires read access to the entire other state.""",
        diagram="""engineer A ---+                        +--> lock object / lease (one writer)
              +--> terraform plan/apply-+
CI runner  ---+                        +--> state object  (versioned, encrypted)
                                                 |
                                   previous versions kept for recovery
run 2 while locked --> "Error acquiring the state lock" (ID, Who, Created)""",
        example="""A team moves from a local file to S3. They add the backend block, run `terraform init -migrate-state`, answer the copy prompt, confirm that a plan shows no changes and only then delete the local file.

```hcl
terraform {
  backend "s3" {
    bucket       = "example-tfstate"
    key          = "prod/network/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform init -migrate-state
Initializing the backend...
Successfully configured the backend "s3"! Terraform will automatically
use this backend unless the backend configuration changes.
$ terraform plan
No changes. Your infrastructure matches the configuration.
```

The clean plan is the proof of migration. A plan that wants to create everything means the new backend is empty: stop.""",
        commands="""terraform init -migrate-state       # copy existing state into a newly configured backend
terraform init -reconfigure         # change backend settings WITHOUT copying state
terraform state pull > backup.tfstate   # snapshot before state surgery; file contains secrets
terraform plan -lock-timeout=5m     # wait for another run instead of failing
terraform force-unlock LOCK_ID      # only after proving the holder is dead
aws s3api list-object-versions --bucket example-tfstate --prefix prod/network/   # recovery points""",
        failures=(
            ("Error acquiring the state lock", "Read ID, Who, Operation and Created, then check that job or person", "Wait for the holder, or force-unlock that ID once it is confirmed dead"),
            ("Error: Backend initialization required, please run terraform init", "Backend configuration changed since the working directory was initialised", "Run init with -migrate-state to carry state across or -reconfigure to adopt it"),
            ("Failed to save state after apply and an errored.tfstate file appears", "Check backend permissions and connectivity; keep the file", "Restore access and upload that file with terraform state push errored.tfstate"),
            ("State is wrong or truncated after a bad operation", "Compare object versions and their serial numbers", "Restore the last good version from bucket versioning and re-plan"),
        ),
        real="""State buckets are tier-zero assets. Access is by role, usually CI for writes and a few engineers for break-glass reads; access logging is on, versioning and lifecycle rules are set, and cross-region replication is added where recovery requires it. One key per component and environment keeps a network change from locking application deploys. Stale locks usually come from cancelled or killed CI jobs, so pipelines send a graceful interrupt and serialise runs per state. Vault or the cloud KMS holds the encryption key, the identity provider federates engineers and runners into the role, and audit logs answer who read the state.""",
        quiz=(
            ("What problem does state locking solve?", "Two runs writing the same state at the same time", ("Unauthorised users reading secrets from state", "Resources being changed in the cloud console", "Providers being upgraded without review"), "Locking serialises writers."),
            ("Why enable versioning on a state bucket?", "To recover an earlier state after corruption or a mistake", ("To let two applies run at once", "To shorten plan times", "To encrypt the state"), "It is the simplest reliable backup."),
            ("Who can read outputs through terraform_remote_state?", "Anyone given read access to that whole state", ("Anyone, with access limited to only the output values", "Only the module that wrote them", "Only HCP Terraform users"), "Access to outputs implies access to the full state object."),
        ),
    ),
    _P + "06-workspaces-and-environments": Entry(
        explain="""A CLI **workspace** is a named state for the same configuration and backend. `terraform workspace new staging` creates an empty state; `terraform.workspace` returns the current name so code can vary names or sizes. With the S3 backend, non-default workspaces are stored under an `env:/<name>/` prefix by default; locally they live in `terraform.tfstate.d/`.

What workspaces do **not** separate: code, provider credentials, backend permissions. Someone who can write staging state can usually write production state, and the only thing choosing between them is a setting on your machine that no file in the pull request shows. HashiCorp's own guidance is that they are not suitable where environments need strong isolation.

#### Ways to model environments

- **Workspaces**: good for short-lived copies such as a per-branch test stack.
- **Directory per environment**: each has its own backend, credentials and tfvars, calling shared modules. Differences are visible and blast radius is small, at the cost of some repeated wiring.
- **Separate cloud accounts or subscriptions**: the strongest boundary, normally combined with directories.

HCP Terraform also uses the word workspace, but there it means a unit with its own state, variables, permissions and run history, which is much closer to the directory model.

Promotion should move the same module version from dev to staging to production, so what you tested is what you ship.""",
        diagram="""CLI workspaces (one backend, one credential)        directory per environment
  main.tf                                             modules/web/
   |- state: default                                  envs/dev/      -> state A, dev account
   |- state: env:/staging/...                         envs/staging/  -> state B, staging account
   +- state: env:/prod/...                            envs/prod/     -> state C, prod account""",
        example="""An engineer meant to test a smaller instance type in staging and applied it to production: the shell was still on the `prod` workspace from the day before. The review moves production into its own directory with its own backend and role, keeps workspaces only for throwaway review stacks, and adds a guard so a wrong workspace cannot plan silently.

```hcl
resource "terraform_data" "guard" {
  lifecycle {
    precondition {
      condition     = terraform.workspace != "default"
      error_message = "Select a named workspace before planning."
    }
  }
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform workspace list
  default
* prod
  staging
$ terraform workspace show
prod
```

In CI the pipeline sets `TF_WORKSPACE`, prints it in the plan job and requires the approver to see it.""",
        commands="""terraform workspace show              # check before every plan
terraform workspace list              # the asterisk marks the current one
terraform workspace new review-142    # new empty state for a temporary stack
terraform workspace select staging    # switch state
terraform destroy                     # empty a temporary workspace first
terraform workspace delete review-142 # cannot delete the current or a non-empty workspace without -force""",
        machine="terraform-workspaces",
        run=("terraform workspace list",),
        failures=(
            ("A plan in a new workspace wants to create everything", "terraform workspace show; the new state is empty", "Select the workspace that owns the existing resources"),
            ("Resource name already exists when applying a second workspace", "Look for names that do not include the workspace or environment", "Include terraform.workspace in names that must be unique"),
            ("Workspace is not empty when deleting", "terraform state list in that workspace", "Destroy its resources first rather than forcing deletion"),
            ("CI plans against the default workspace", "Print the workspace in the job and check TF_WORKSPACE", "Set TF_WORKSPACE explicitly in the pipeline for each environment"),
        ),
        real="""Larger organisations converge on an account or subscription per environment, a state per component per environment, and pipelines that promote a tagged module version. Production applies need approval and use a role that dev pipelines cannot assume. Temporary workspaces are useful for pull request preview stacks, provided a scheduled job destroys old ones; orphaned stacks are a regular source of surprise cloud bills. Environment names flow onward as tags, which monitoring uses to route alerts (production pages, staging does not), Ansible uses to group hosts and finance uses to split cost.""",
        quiz=(
            ("What do two CLI workspaces of one configuration NOT share?", "State", ("Code", "Backend", "Provider configuration"), "Each workspace has its own state only."),
            ("Why are directories or accounts preferred for production isolation?", "They separate credentials and blast radius, not just state", ("They make plans run faster on large estates", "They remove the need for any state locking", "They stop providers from being upgraded"), "A workspace switch is not a security boundary."),
            ("Which variable selects a workspace in an automated run?", "TF_WORKSPACE", ("TF_ENV", "TF_STATE", "TF_VAR_workspace"), "It avoids relying on whatever was last selected."),
        ),
    ),
    _P + "07-plan-apply-workflows-in-ci": Entry(
        explain="""Applying from laptops means unreviewed changes, long-lived credentials and no record. A pipeline fixes all three: every change is planned on a pull request, reviewed, and applied by one identity.

#### The flow

1. On pull request: `fmt -check`, `init`, `validate`, then `plan -out=tfplan`; post the readable plan to the review.
2. Policy and security checks run against `terraform show -json tfplan`.
3. After approval and merge: apply **that saved plan**. If state changed since it was made, Terraform refuses with "Saved plan is stale", which is the safety you want.

#### Automation settings

`-input=false` stops a job hanging on a prompt, `TF_IN_AUTOMATION=1` trims advice from output, and `plan -detailed-exitcode` returns 0 for no changes, 1 for error and 2 for changes, so a job can branch on it.

#### Security

A plan runs provider code and data sources, so a pull request from an untrusted author can execute code with your credentials. Give the plan job a read-only role and the apply job a separate role that only the protected branch or environment can assume, using OIDC federation instead of stored keys. Saved plan files can contain secrets in clear text; keep them as short-lived, access-restricted artifacts.

Serialise runs per state with the CI system's concurrency control; locking alone turns parallel runs into failures.""",
        diagram="""pull request --> fmt/validate --> plan (read-only role) --> tfplan artifact
                                        |                        |
                                   policy check            comment on review
                                                                 |
merge to main --> approval gate --> apply tfplan (write role, one run per state)
                                        |
                              notify + record commit, plan, approver""",
        example="""Two pull requests are approved the same afternoon. The first merges and applies. The second pipeline tries to apply the plan it saved before that and stops: state has a newer serial. The right response is to re-plan on the updated branch, read the new plan and approve again, not to switch the pipeline to a bare `apply -auto-approve`.

Illustrative output (not captured from a live system):

```bash
$ terraform plan -input=false -detailed-exitcode -out=tfplan
Plan: 1 to add, 0 to change, 0 to destroy.
$ echo $?
2
$ terraform apply -input=false tfplan
Error: Saved plan is stale
```

The team also adds a rule that a plan containing destroys needs a second approver. It is implemented by reading the plan JSON, counting entries in `resource_changes` whose actions include `delete`, rather than by parsing coloured text output.""",
        commands="""export TF_IN_AUTOMATION=1
terraform init -input=false -lockfile=readonly     # fail if the lock file would change
terraform plan -input=false -detailed-exitcode -out=tfplan   # exit 0 none, 1 error, 2 changes
terraform show -no-color tfplan                    # text for the review comment
terraform show -json tfplan > plan.json            # input for policy checks
jq '[.resource_changes[] | select(.change.actions | index("delete"))] | length' plan.json
terraform apply -input=false tfplan                # applies only what was reviewed""",
        failures=(
            ("Error: Saved plan is stale", "Another apply changed state after this plan was created", "Re-plan from the current branch and get the new plan approved"),
            ("Job hangs until timeout during plan or apply", "The log ends at an interactive prompt for a variable or approval", "Run with -input=false and supply every value explicitly"),
            ("Apply job fails on a provider not present that the plan job had", "Plan and apply ran in separate runners without the same initialisation", "Run init from the committed lock file in the apply job before applying the plan"),
            ("Pipeline passes even though the plan failed", "The plan command is piped to another command that returns zero", "Enable pipefail or capture the exit code before processing output"),
        ),
        real="""Many companies use GitHub Actions or GitLab CI with protected environments; others use Atlantis, which plans and applies from pull request comments, or HCP Terraform runs. In all of them the audit answer is the same: commit, plan, approver and job log. Change management often accepts this record as the change ticket for standard changes. A nightly `plan -detailed-exitcode` on every state reports drift to the owning team's channel. The pipeline is the joint with everything else: it can trigger an Ansible playbook after creating hosts, register monitors, and open a ticket when a policy check needs an exception.""",
        quiz=(
            ("What does exit code 2 mean with plan -detailed-exitcode?", "The plan succeeded and contains changes", ("The plan failed with an error", "The state is locked by another run", "Nothing would change"), "0 is no changes and 1 is an error."),
            ("Why apply a saved plan file rather than re-planning at apply time?", "It applies exactly what was reviewed", ("It skips state locking", "It works without credentials", "It never fails part way"), "A fresh plan could differ from the approved one."),
            ("Why should the plan job for untrusted pull requests have limited permissions?", "Planning can execute code through providers and data sources", ("Plans always modify resources", "Plan files are public by default", "Read-only roles make plans faster"), "Treat plan as code execution."),
        ),
    ),
    _P + "08-drift-detection-and-import": Entry(
        explain="""**Drift** is any difference between what state records and what really exists: a console edit, an autoscaler, another tool, a manual deletion. Terraform finds it because each plan refreshes tracked objects through the provider. It cannot see objects it never tracked, and it compares only attributes the provider reads.

#### Three answers to drift

- **Revert**: apply the configuration and overwrite the manual change.
- **Accept**: change the code to match, so the plan becomes clean.
- **Ignore**: `lifecycle { ignore_changes = [desired_capacity] }` where another system legitimately owns the value.

`terraform plan -refresh-only` shows what changed outside Terraform without proposing to undo it; `apply -refresh-only` writes those facts into state.

#### Adopting existing objects

`terraform import ADDRESS ID` records an object in state; you write the matching block yourself. From 1.5 an `import` block does it in the plan, so it is reviewable, and `plan -generate-config-out=generated.tf` can draft the configuration (experimental, and the draft needs tidying). The ID format is specific to each resource type, listed at the end of its provider documentation.

The goal of an import is a plan with no changes. Until then the code does not describe reality, and applying may alter or replace a live system.""",
        diagram="""console edit / script / autoscaler
            |
            v
   real object  !=  state  --refresh during plan-->  drift reported
                                  |
          +-----------------------+------------------------+
          | apply (revert)        | edit code (accept)     | ignore_changes (other owner)

unmanaged object --import block / terraform import--> state --plan until "No changes" """,
        example="""During an incident someone opens port 8080 on a security group in the console. The nightly plan reports it. The owner confirms it was temporary, so the next apply removes it. The same week a hand-made log bucket is brought under management with an import block.

```hcl
import {
  to = aws_s3_bucket.logs
  id = "example-app-logs"
}
resource "aws_s3_bucket" "logs" {
  bucket = "example-app-logs"
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform plan
  # aws_s3_bucket.logs will be imported

Plan: 1 to import, 0 to add, 0 to change, 0 to destroy.
```

The reviewer checks that change and destroy are both zero. After the apply the import block can be deleted or kept as a record. Versioning and encryption are separate resources in current AWS provider releases, so they need their own imports.""",
        commands="""terraform plan -refresh-only            # what changed outside Terraform
terraform apply -refresh-only           # accept those facts into state only
terraform plan -detailed-exitcode       # exit 2 from a scheduled job means drift or unapplied code
terraform import aws_s3_bucket.logs example-app-logs     # CLI form, changes state immediately
terraform plan -generate-config-out=generated.tf         # draft config for import blocks
terraform state show aws_s3_bucket.logs  # compare recorded attributes with your block""",
        failures=(
            ("Error: Cannot import non-existent remote object", "Check the ID format for that type and the provider region and account", "Correct the import ID or point the provider at the right region or account"),
            ("Error: Resource already managed by Terraform", "terraform state list shows the address", "Do not import again; rename or edit the existing managed block"),
            ("Plan after import wants to replace the resource", "Find the argument marked forces replacement", "Change the code to the real value before applying anything"),
            ("The same attribute drifts again every night", "Identify which system writes it, for example an autoscaler or tagging tool", "Give the attribute one owner and add ignore_changes if the other system keeps it"),
        ),
        real="""Scheduled drift plans run against every state and post results to the owning team; a drift that persists becomes a ticket. Cloud audit logs such as CloudTrail say who made the change, which turns "something drifted" into a conversation with a person or a tool. Console write access in production is removed or limited to break-glass roles, which prevents most drift. Big import programmes start with the resources that are risky to lose (state stores, DNS zones, databases), import them with `prevent_destroy`, and proceed in small reviewed batches. Ansible has its own drift problem inside the server; check mode covers that layer because Terraform cannot see it.""",
        quiz=(
            ("What does a refresh-only apply change?", "Only the state", ("The real resources", "The configuration files", "The provider versions"), "It records reality without altering it."),
            ("Which proves an import is complete?", "A plan showing no changes", ("A successful import message", "The resource appearing in state list", "A new state serial"), "Only a clean plan shows code and reality agree."),
            ("When is ignore_changes appropriate?", "When another system legitimately manages that attribute", ("Whenever a plan shows any difference at all", "When an import ID cannot be found", "Before destroying a resource"), "It documents shared ownership of one field."),
        ),
    ),
    _P + "09-policy-as-code-with-sentinel-opa": Entry(
        explain="""Code review catches mistakes only when the reviewer knows the rule. **Policy as code** writes rules such as "no public buckets", "every resource has an owner tag" or "only approved instance types" as programs that run against each plan and block the apply when they fail.

#### Where checks can run

- In the module: `validation`, `precondition` and `postcondition` blocks, and `check` blocks (1.5 and later, warnings only).
- On the plan: **Open Policy Agent** with Rego, typically through Conftest against `terraform show -json`; or **Sentinel**, HashiCorp's language in HCP Terraform and Terraform Enterprise.
- In the cloud: service control policies and admission rules, which still apply when someone bypasses Terraform.

Sentinel enforcement levels are advisory (warn), soft-mandatory (can be overridden with permission) and hard-mandatory (no override). HCP Terraform also runs OPA policies with advisory and mandatory levels.

#### Design

The plan JSON lists `resource_changes`, each with `type`, `change.actions` and `change.after`. Evaluate only resources being created or updated, and remember that values unknown until apply are absent from `after`, so a rule must decide whether missing means pass or fail. Start new rules as advisory, measure violations, fix them, then enforce. Every rule needs an owner, a message that says how to fix it, and tests.""",
        diagram="""terraform plan -out=tfplan
        |
terraform show -json tfplan --> plan.json
        |                          |
        |                 OPA/Conftest or Sentinel <-- policy repo (tested, versioned)
        |                          |
        |        advisory: warn  | soft: override by approver | hard: stop
        v                          v
      apply  <-------------------- pass""",
        example="""Security requires that no security group rule opens SSH to the internet. The rule reads the plan, not the HCL, so it also catches values passed through variables and modules. (Rego v1 syntax, the default from OPA 1.0.)

```rego
package main

deny contains msg if {
  rc := input.resource_changes[_]
  rc.type == "aws_vpc_security_group_ingress_rule"
  rc.change.after.cidr_ipv4 == "0.0.0.0/0"
  rc.change.after.from_port == 22
  msg := sprintf("%s opens SSH to the internet", [rc.address])
}
```

Illustrative output (not captured from a live system):

```bash
$ conftest test plan.json
FAIL - plan.json - main - aws_vpc_security_group_ingress_rule.admin opens SSH to the internet

1 test, 0 passed, 0 warnings, 1 failure, 0 exceptions
```

This rule is deliberately narrow and has gaps (port ranges that include 22, other rule resource types), which is why the policy gets test cases for each way of expressing the same exposure.""",
        commands="""terraform show -json tfplan > plan.json
jq -r '.resource_changes[] | "\\(.change.actions|join(",")) \\(.address)"' plan.json   # what policy sees
conftest test plan.json                 # policies from ./policy by default
conftest verify                         # run the policy unit tests
opa test policy/ -v                     # same idea with OPA itself
sentinel test                           # Sentinel test cases, with the Sentinel CLI""",
        failures=(
            ("A policy passes a resource that clearly violates it", "Inspect change.after in plan.json; the value may be unknown or in another resource type", "Handle unknown and alternative resources explicitly and add a failing test case"),
            ("Conftest reports zero tests or passes everything", "Check the package name, rule names and the Rego version syntax", "Use the main package with deny rules or point conftest at the right namespace and folder"),
            ("Policy blocks deletion of an old non-compliant resource", "Look at change.actions for delete with a null after value", "Evaluate only create and update actions so cleanup is allowed"),
            ("Teams routinely override a soft-mandatory policy", "Review override history and which rule it is", "Fix the rule or provide an approved exception path instead of habitual override"),
        ),
        real="""Security owns a policy repository, platform engineering wires it into every pipeline, and exceptions are recorded with an owner and an expiry date. A new rule runs as advisory for a few weeks to size the backlog before it blocks anyone. Because Terraform is not the only way to change a cloud, the same intent is enforced again as organisation policies, and Kubernetes manifests get the equivalent treatment from admission controllers such as Gatekeeper or Kyverno. Violations feed a dashboard so auditors can see which controls ran on which change.""",
        quiz=(
            ("Why evaluate policy against the plan JSON rather than the .tf files?", "It shows the resolved values that will actually be applied", ("It is the only format that can be committed to Git", "It does not require running terraform", "It already excludes all secrets"), "Variables and modules are resolved in the plan."),
            ("Which Sentinel level cannot be overridden?", "hard-mandatory", ("soft-mandatory", "advisory", "mandatory-overridable"), "Soft-mandatory allows an authorised override."),
            ("Why keep cloud-side guardrails as well as pipeline policy?", "Changes can be made without going through Terraform", ("Pipeline policy cannot read any tags", "Cloud guardrails replace code review", "OPA only runs on Kubernetes"), "Defence in depth covers consoles and scripts."),
        ),
    ),
    _P + "10-enterprise-module-registry-patterns": Entry(
        explain="""Once many teams write Terraform, copy-and-paste produces dozens of slightly different VPCs and databases. A **module registry** publishes approved modules with versions and documentation, so teams consume a supported building block.

#### How registry modules work

A private registry (HCP Terraform, Terraform Enterprise, GitLab and others) serves modules at `<host>/<org>/<name>/<provider>`. In the HashiCorp registries the source repository is named `terraform-<provider>-<name>` and releases come from semantic version tags. Consumers write `version = "~> 3.2"` and get compatible updates only.

#### Versioning contract

- Patch: fixes with no plan change for correct users.
- Minor: new optional inputs or outputs.
- Major: removed or renamed inputs, changed defaults, or anything that replaces resources. Ship `moved` blocks and an upgrade note.

#### Quality gates

Each module has a narrow purpose, typed and validated inputs, secure defaults, an `examples/` directory and tests. `terraform test` (1.6 and later) runs `.tftest.hcl` files that plan or apply the module and assert on results; mocking providers arrived in 1.7. Release only from CI after those pass.

#### Trade-off

Strict modules give consistency but queue every new need behind the platform team. Allow contributions, document an escape path, and measure how many states run old versions, because publishing a fix does nothing until consumers upgrade.""",
        diagram="""module repo (terraform-aws-postgres)
   PR --> fmt, validate, terraform test, security scan --> tag v3.2.0
                                                            |
                                             private registry (docs + versions)
                                                            |
          team A: ~> 3.2            team B: ~> 3.1             team C: 2.x (needs upgrade)""",
        example="""A fix turns on deletion protection by default. For consumers that is a behaviour change, so the owners release it as 4.0.0 with an upgrade note rather than slipping it into 3.2.1. A test guards the default.

```hcl
# tests/defaults.tftest.hcl
run "protected_by_default" {
  command = plan
  assert {
    condition     = aws_db_instance.this.deletion_protection
    error_message = "deletion_protection must default to true"
  }
}
```

Illustrative output (not captured from a live system):

```bash
$ terraform test
tests/defaults.tftest.hcl... pass
  run "protected_by_default"... pass

Success! 1 passed, 0 failed.
```

The consumer then changes `version = "~> 3.2"` to `"~> 4.0"`, runs `terraform init -upgrade` and reads the plan before merging.""",
        commands="""terraform login app.terraform.io           # store a token for the private registry
terraform init -upgrade                     # move to the newest version the constraint allows
terraform test                              # run the module's .tftest.hcl files
terraform validate                          # in each examples/ directory too
terraform-docs markdown table . > README.md # input and output docs from the code (separate tool)
git tag -a v4.0.0 -m "deletion protection on by default" && git push origin v4.0.0""",
        failures=(
            ("Error: Failed to query available module versions or unauthorized", "Check the registry hostname, organisation and the token available to the runner", "Provide a valid registry token to CI through its secret store"),
            ("No available releases match the given constraints", "Compare the constraint with published tags; pre-releases need exact selection", "Publish the tag or widen the constraint to a released version"),
            ("A minor upgrade replaces a database", "Read the changelog and the forces replacement line in the plan", "Stop, pin the previous version and have the release re-cut as a major with moved blocks"),
            ("Consumers stay on an old vulnerable version", "Inventory module versions across all repositories and states", "Open automated upgrade pull requests and set a support deadline"),
        ),
        real="""A platform team publishes a small catalogue: network, cluster, database, service. Each has an owner, a support policy such as current and previous major, and a dashboard showing which states use which version. Policy checks can require that databases come only from the approved module. Upgrade pull requests are generated by a dependency bot and planned by CI. The modules are where cross-tool wiring is standardised: backup tags the backup system selects on, monitoring registration, log shipping, secret paths in Vault and the labels that let the incident tool find an owner.""",
        quiz=(
            ("A release removes an input variable. Which version number should change?", "Major", ("Minor", "Patch", "None, only the changelog"), "It breaks existing callers."),
            ("What does ~> 3.2 allow?", "3.2 and later 3.x releases", ("Only 3.2.0", "Any version from 3.2 including 4.x", "3.2.x patch releases only"), "The rightmost component given may increase."),
            ("Publishing a fixed module version protects existing deployments when?", "Consumers upgrade and apply it", ("Immediately on publish", "At their next plan even if pinned", "When the old tag is renamed"), "Pinned consumers do not move by themselves."),
        ),
    ),
}
