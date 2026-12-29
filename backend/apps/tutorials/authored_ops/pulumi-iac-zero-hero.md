@@ pulumi-iac-zero-hero-m01-pulumi-projects-and-stacks
summary: Create a Pulumi project, understand what a stack is, and run your first preview, update and destroy.
minutes: 30
== overview
Pulumi is an infrastructure as code tool where you describe cloud resources in a general programming language such as Python or TypeScript. You run the program, Pulumi compares what it declares with what it deployed last time, and makes the cloud match.

Two units organise the work. A project is a directory with a `Pulumi.yaml` file and a program. A stack is one independent instance of that program with its own configuration and state, typically one per environment or region. The same code therefore creates `dev` and `prod` without copies.

It suits teams that want loops, functions, packages and tests around infrastructure. It is a poor fit where reviewers cannot read the chosen language, or where a small static setup is already well served by the tool the team knows.
== how
`pulumi up` starts a language host that executes your program. Each resource constructor does not call the cloud directly: it registers the desired resource with the Pulumi engine. The engine compares the registration with the stack's state and asks a provider plugin to create, update, replace or delete.

State records every managed resource, its inputs, outputs and provider ID. It lives in a backend (Pulumi Cloud by default, or object storage, or local files). Resources are identified by a URN built from stack, project, type and logical name.

The physical name in the cloud usually gets a random suffix (auto-naming), so a replacement can be created before the old one is deleted.

| File or item | Holds | Commit to Git |
|---|---|---|
| `Pulumi.yaml` | Project name and runtime | Yes |
| `Pulumi.<stack>.yaml` | Config values for one stack | Yes, secrets are encrypted |
| Program (`__main__.py`) | Desired resources | Yes |
| State | What actually exists | No, the backend keeps it |

> [!GOTCHA] Changing the logical name (the first constructor argument) changes the URN. Pulumi sees a new resource and a removed one, so it creates and deletes instead of renaming.
== diagram flow | What happens during pulumi up
Program :: your code runs and declares resources
Engine :: compares declarations with saved state
Providers :: plugins call the cloud APIs
State :: results are written back to the backend
== walkthrough
Create a project and a stack, look at the preview before applying, then set a config value that differs per stack.
== example Project file and first program
`pulumi new aws-python` generates these; this is the trimmed result with a single bucket.
```python
import pulumi
import pulumi_aws as aws

config = pulumi.Config()
owner = config.require("owner")

assets = aws.s3.Bucket("assets", tags={"owner": owner, "stack": pulumi.get_stack()})

pulumi.export("bucket_name", assets.id)
```
== example Create the stack and set configuration
```bash
$ pulumi stack init dev
Created stack 'dev'
$ pulumi config set aws:region us-east-1
$ pulumi config set owner web-team
$ pulumi config
KEY         VALUE
aws:region  us-east-1
owner       web-team
```
== example Preview, apply and read the output
```bash
$ pulumi up
Previewing update (dev)

     Type                 Name            Plan
 +   pulumi:pulumi:Stack  shop-infra-dev  create
 +   └─ aws:s3:Bucket     assets          create

Resources:
    + 2 to create

Do you want to perform this update? yes
Updating (dev)
...
Outputs:
    bucket_name: "assets-3f9c1a2"

Resources:
    + 2 created
```
== fail "Missing required configuration variable"
cause: The program calls `config.require` for a key that the selected stack does not set. Each stack has its own values, so a new stack starts empty.
fix: Set the key on that stack with `pulumi config set`, or use `config.get` with a default if it is optional.
check: pulumi config --stack prod
```output
KEY         VALUE
aws:region  us-east-1
```
== fail "no stack selected"
cause: The command was run in a project directory where no stack is current, common on a fresh checkout or CI runner.
fix: Run `pulumi stack select <name>` or pass `--stack <name>` to the command.
check: pulumi stack ls
```output
NAME  LAST UPDATE  RESOURCE COUNT
dev   2 days ago   2
```
== fail The update wants to create resources that already exist
cause: A different stack or backend is selected, so the engine reads an empty state and plans everything as new.
fix: Check which backend you are logged into and which stack is current before applying. Cancel at the confirmation prompt.
check: pulumi whoami -v
```output
User: ops
Backend URL: file://~
```
== practice
Create a project with stacks `dev` and `qa`, give them different `owner` values and deploy both. Verify with `pulumi stack ls` that each reports its own resource count and that the two bucket names differ. Then run `pulumi destroy --stack qa` and confirm `dev` is untouched with a `pulumi preview --stack dev` that reports everything unchanged.
== real
Teams usually map one stack to one environment and region, and split projects by rate of change and ownership: network, data and services separately, so an application deploy cannot damage the database. The trade-off is wiring between stacks. The recurring mistake is a single large project whose previews take minutes and whose every change touches everything, which is painful to split later because resources must be moved between states.
== takeaways
- A project is the program; a stack is one deployed instance of it.
- State, not your code, tells Pulumi what already exists.
- Logical names form identity, physical names get suffixes.
- Read the preview before approving, especially any replace or delete.

> [!TIP] Put `pulumi.get_stack()` into resource tags. When someone finds a resource in the cloud console, they can tell which stack owns it.
== quiz
? What is a Pulumi stack?
+ One deployed instance of a project with its own config and state
- The list of all provider plugins that a program has to download
- The call stack of the Python program while it is being executed
- A single cloud resource group created for each project by default
= Stacks isolate environments that share code.
? You rename the first argument of a bucket from "assets" to "static". What does the preview show?
+ A new bucket to create and the old one to delete
- An in-place rename of the existing bucket
- No change, since only the tags matter to identity
- An error that logical names cannot be changed
= The logical name is part of the URN.
? Where is the record of what Pulumi has deployed?
+ In the stack's state, stored in the backend
- In Pulumi.yaml next to the runtime setting
- In the cloud provider's resource tags only
- In the Python bytecode cache of the project
= The engine diffs against state.
? A CI job fails with a missing required config key only for prod. Why?
+ The key was set on other stacks but not on prod
- Required keys are only allowed on dev stacks
- Production stacks ignore the stack config file
- The provider plugin filters config in production
= Config is per stack.
? Which file should not be kept in Git as your source of truth?
+ The state of the stack
- Pulumi.yaml
- Pulumi.dev.yaml
- __main__.py
= State belongs to the backend and changes with every update.

@@ pulumi-iac-zero-hero-m02-python-ts-resource-definitions
summary: Declare resources in Python or TypeScript and work correctly with Outputs that are not known until deployment.
minutes: 35
== overview
Writing infrastructure in a real language gives you loops, functions, types and editor completion. A resource is an object; its arguments are the desired settings; its properties are what the provider returns.

The catch that trips every newcomer: many of those properties are not known when your code runs. A bucket ARN or instance IP exists only after creation. Pulumi represents such values as `Output` objects, which also carry the dependency between resources.

Use the language to remove repetition, not to build cleverness. A loop over a list of queues is good. Infrastructure whose shape depends on calls to external services at run time is hard to review and produces surprising diffs. Most early errors in Pulumi programs come from treating such a value as if it were already here.
== how
A constructor registers the resource and returns immediately. Its attributes are `Output[T]`: a value that will exist later plus the set of resources it came from. When you pass an Output into another resource's argument, Pulumi records the dependency and orders the operations. Independent resources are created in parallel.

To compute from an Output, use `apply`, which runs your function once the value is known and returns a new Output. For strings, use `pulumi.Output.concat` or `format` in Python and `pulumi.interpolate` in TypeScript. During a preview of new resources the value is unknown, so the function inside `apply` may not run.

| Need | Python | TypeScript |
|---|---|---|
| Transform a value | `o.apply(fn)` | `o.apply(fn)` |
| Build a string | `Output.concat(...)` | ``interpolate`...` `` |
| Combine several | `Output.all(a, b)` | `all([a, b])` |
| Force ordering | `ResourceOptions(depends_on=[x])` | `{ dependsOn: [x] }` |

> [!GOTCHA] Creating resources inside `apply` hides them from previews when the value is unknown. The plan you approved can then differ from what is applied.
== diagram flow | How a value travels between resources
Bucket declared :: constructor returns at once
ARN output :: unknown until the bucket exists
Policy argument :: receives the output and records a dependency
Ordering :: engine creates the bucket before the policy
== walkthrough
A loop creates several queues, an IAM policy consumes their ARNs, and the same idea is shown in TypeScript.
== example Python: loop, then combine outputs
```python
import json
import pulumi
import pulumi_aws as aws

queues = [aws.sqs.Queue(n, visibility_timeout_seconds=60) for n in ["orders", "emails"]]

policy_doc = pulumi.Output.all(*[q.arn for q in queues]).apply(
    lambda arns: json.dumps({
        "Version": "2012-10-17",
        "Statement": [{"Effect": "Allow", "Action": "sqs:SendMessage", "Resource": arns}],
    })
)

aws.iam.Policy("send", policy=policy_doc)
pulumi.export("queue_urls", [q.id for q in queues])
```
== example TypeScript: interpolate a URL
```typescript
import * as pulumi from "@pulumi/pulumi";
import * as aws from "@pulumi/aws";

const bucket = new aws.s3.Bucket("site");

export const endpoint = pulumi.interpolate`https://${bucket.bucketRegionalDomainName}/index.html`;
```
== example Preview shows the dependency order result
```bash
$ pulumi preview
     Type                 Name            Plan
 +   pulumi:pulumi:Stack  shop-infra-dev  create
 +   ├─ aws:sqs:Queue     orders          create
 +   ├─ aws:sqs:Queue     emails          create
 +   └─ aws:iam:Policy    send            create

Outputs:
    queue_urls: [
        [0]: output<string>
        [1]: output<string>
    ]

Resources:
    + 4 to create
```
== fail "Calling __str__ on an Output[T] is not supported"
cause: An Output was placed in an f-string or `+` expression, so Python tried to turn a not-yet-known value into text. In some places the warning text ends up inside a resource name or policy.
fix: Use `pulumi.Output.concat`, `Output.format` or `apply`.
check: grep -nE 'f".*\{[a-z_]+\.(id|arn)\}' __main__.py
```output
7:url = f"arn-is-{bucket.arn}"
```
== fail "Duplicate resource URN ... try giving it a unique name"
cause: A loop or helper function created two resources of the same type with the same logical name.
fix: Derive the logical name from something unique in each iteration, such as the queue name. Avoid list positions, because removing an item renumbers the rest and replaces them.
check: pulumi preview
```output
error: Duplicate resource URN 'urn:pulumi:dev::shop-infra::aws:sqs/queue:Queue::queue'; try giving it a unique name
```
== fail A resource is created before something it needs
cause: The dependency is real but not expressed through any Output, for example a function that needs an IAM policy attachment to exist first.
fix: Add `opts=pulumi.ResourceOptions(depends_on=[attachment])`.
check: pulumi stack graph deps.dot && grep -c attachment deps.dot
```output
1
```
== practice
Extend the Python program so each queue also gets a dead letter queue and a redrive policy built with `apply` from the dead letter queue ARN. Success means `pulumi up` completes, `aws sqs get-queue-attributes` on each main queue shows a `RedrivePolicy` with the right ARN, and removing one queue name from the list deletes only that pair.
== real
Teams write helper functions for their standards (tags, encryption, naming) so reviewers see intent rather than forty properties. Problems appear when helpers grow conditionals for every team, and when logical names come from data that changes order. Keep programs deterministic: no timestamps or random values in arguments, or every preview shows changes and people stop reading it.
== takeaways
- Outputs are future values that also carry dependencies.
- Transform them with `apply`, `concat` or `interpolate`, not string operators.
- Logical names must be unique and stable.
- Use `depends_on` only for dependencies no Output expresses.

> [!TIP] `pulumi preview --diff` prints property-level changes. Use it whenever a loop or helper was edited.
== quiz
? Why is a new bucket's ARN an `Output[str]` rather than a `str`?
+ It is not known until the provider has created the bucket
- Python cannot represent ARN values as ordinary strings
- The ARN is a secret that has to stay encrypted in memory
- Outputs are needed only for values exported from a stack
= The value arrives later and remembers where it came from.
? How does Pulumi know a policy must be created after a queue?
+ The queue's Output is passed into the policy's arguments
- Resources are created in the order the lines appear
- IAM resources are always created at the very end
- Logical names are sorted alphabetically before creation
= Outputs record dependencies.
? A preview of new resources does not run the code inside an `apply`. Why?
+ The input value is still unknown at preview time
- Previews never execute any part of the program
- The provider plugin is not installed for previews
- `apply` functions run only during `pulumi destroy`
= There is nothing to pass to the function yet.
? Queues are named by list index. You remove the first list entry. What happens?
+ Later queues shift names, causing replacements and a delete
- Only the first queue is deleted and others are untouched
- The preview fails because lists cannot shrink
- Pulumi matches queues by their cloud tags instead
= Identity follows the logical name.
? When is `depends_on` the right tool?
+ A real ordering need that no passed value expresses
- Every time one resource uses another resource's ID
- To make independent resources deploy one at a time for speed
- To stop a resource from ever being replaced
= Passed Outputs already create ordering.

@@ pulumi-iac-zero-hero-m03-state-and-backends
summary: Choose a backend, protect and repair state, import existing resources and share outputs between stacks.
minutes: 40
== overview
State is Pulumi's memory: which resources belong to a stack, their provider IDs and last known properties. Lose it and Pulumi no longer knows that your database exists; corrupt it and updates try the wrong things.

A backend stores state. Pulumi Cloud adds concurrency control, history, access control and a web view. A self-managed backend (S3, Azure Blob, Google Cloud Storage or a local directory) keeps everything in storage you run.

Choose self-managed when policy requires state in your own account and you are willing to own locking, backups, access and secrets setup. A local file backend is for learning; on a team it guarantees that two people hold different truths. Every command in this module either reads that memory, protects it or edits it, so know which before running one.
== how
The state is a JSON document per stack containing a list of resources keyed by URN, with inputs, outputs, dependencies and any pending operations. In a self-managed backend it sits under `.pulumi/stacks/<project>/<stack>.json`, with lock files under `.pulumi/locks/`. Secret values are encrypted by the stack's secrets provider; other values are readable.

The engine saves state as each operation finishes, so an interrupted update leaves a partial but accurate record, plus a pending operation for anything in flight.

`pulumi import` adopts an existing cloud resource into state and prints matching code. A `StackReference` reads another stack's outputs.

| Command | Effect on cloud | Effect on state |
|---|---|---|
| `pulumi import` | None | Adds a resource |
| `pulumi state delete` | None | Forgets a resource |
| `pulumi state unprotect` | None | Clears the protect flag |
| `pulumi refresh` | Read only | Updates from reality |
| `pulumi stack export` | None | Writes a copy out |

> [!GOTCHA] `pulumi state delete` does not delete anything in the cloud. The resource keeps running and billing, and the next `up` creates a second one because your code still declares it.
== diagram map | What touches stack state | Stack state
Update :: writes results after each operation
Lock :: keeps a second writer out
Import :: adds existing resources
Export and import :: backup and manual repair
Stack reference :: other stacks read outputs
== walkthrough
Point the CLI at a bucket backend, take a backup, adopt a hand-made resource and read an output from another stack.
== example Log in to an S3 backend and back up
```bash
$ pulumi login s3://acme-pulumi-state
Logged in to workstation as ops (s3://acme-pulumi-state)
$ pulumi stack export --file backup-prod.json
$ jq '.deployment.resources | length' backup-prod.json
23
```
== example Adopt an existing bucket
```bash
$ pulumi import aws:s3/bucket:Bucket legacy acme-legacy-logs
Previewing import (prod)

     Type              Name    Plan
     pulumi:pulumi:Stack  shop-prod
 =   └─ aws:s3:Bucket  legacy  import

Resources:
    = 1 to import
    23 unchanged
...
Please copy the following code into your Pulumi application. Not doing so
will cause Pulumi to report that an update will happen on the next update command.
...
```
Imported resources are protected by default until you remove the option.
== example Read a value from the network stack
```python
import pulumi
import pulumi_aws as aws

network = pulumi.StackReference("organization/network/prod")
vpc_id = network.require_output("vpc_id")

sg = aws.ec2.SecurityGroup("api", vpc_id=vpc_id)
```
== fail "the stack is currently locked by 1 lock(s)"
cause: Another update is running against the same self-managed stack, or a previous one was killed and left its lock file.
fix: Confirm that no update is running, including in CI, then run `pulumi cancel` for that stack and follow with `pulumi refresh`.
check: pulumi cancel --stack prod
```output
This will irreversibly cancel the currently running update for 'prod'!
Please confirm that this is what you'd like to do by typing `prod`:
```
== fail Warning about pending operations from a previous deployment
cause: The CLI was interrupted while a create or delete was in flight, so state does not know whether it succeeded.
fix: Check the cloud for the resource. Run `pulumi refresh` and answer its prompts for pending creates, importing the ID if the resource exists.
check: pulumi stack export | jq '.deployment.pending_operations'
```output
[
  {
    "resource": { "urn": "urn:pulumi:prod::shop::aws:rds/instance:Instance::orders", ... },
    "type": "creating"
  }
]
```
== fail Stack reference returns nothing or errors on a missing output
cause: The referenced name is incomplete or wrong, the other stack never exported that key, or your identity has no access to it.
fix: Use the fully qualified `organization/project/stack` form and `require_output` so absence fails loudly.
check: pulumi stack output --stack organization/network/prod
```output
Current stack outputs (1):
    OUTPUT     VALUE
    subnet_id  subnet-0a1b2c3d
```
== practice
Create a bucket by hand, import it into a stack and paste the generated code into your program. You are done when `pulumi preview` reports no changes for it. Then export the state, run `pulumi state delete` on that URN with protection removed, preview again to see Pulumi plan a create, and restore with `pulumi stack import --file` from your backup.
== real
For self-managed backends, turn on bucket versioning, encryption and narrow access before the first real stack, because state holds resource details an attacker would value. Restoring an old version is the recovery path, followed by a refresh to catch what changed since. Hand-editing exported JSON works and is how people also destroy stacks: prefer `pulumi state` subcommands and keep the original file.
== takeaways
- State commands change Pulumi's memory, not your cloud.
- Interrupted updates need verification and a refresh, not a blind retry.
- Import before declaring something that already exists.
- Back up state before any manual repair.

> [!TIP] Export the stack to a timestamped file before `state delete`, `state move` or a provider major upgrade. It costs seconds.
== quiz
? What does `pulumi state delete` on an RDS instance do?
+ Removes it from state and leaves the database running
- Deletes the database after taking a final snapshot
- Marks the database for deletion on the next update
- Removes the code that declares the database
= It only edits state.
? A CI runner was killed mid-update and the next run reports a lock. First step?
+ Confirm nothing is still running, then cancel the stale lock
- Delete the state file so that a clean one is generated
- Create a new stack with the same name in another folder
- Run destroy to reset the resources and then redeploy
= A live update must not be interrupted by removing its lock.
? How do you bring a hand-made resource under management without recreating it?
+ Run `pulumi import` and add the matching code
- Declare it with the same physical name and run `up`
- Add its ID to Pulumi.yaml under a resources key
- Tag it with the stack name and run `refresh`
= Refresh does not discover unmanaged resources.
? What is exposed if a state bucket is world readable?
+ Resource details and every value not marked secret
- Nothing, since the whole state file is encrypted
- Only the names of the stacks stored in the bucket
- Only the Python source code of the program
= Secrets are encrypted; everything else is plain.
? After restoring yesterday's state version, what should come next?
+ A refresh and careful preview to catch changes made since
- An immediate `up --yes` to reapply yesterday's resources
- A destroy of the stack to remove any duplicates
- Deleting all lock and history files in the bucket
= Reality may have moved on from the restored record.

@@ pulumi-iac-zero-hero-m04-components-and-modules
summary: Package groups of resources as components with a clear interface, and refactor into them without replacing anything.
minutes: 40
== overview
After a few services you find the same five resources repeated: bucket, encryption, public access block, policy, logging. A component resource wraps such a group behind one class with a few inputs and outputs. Ordinary language packages then distribute it.

The value is policy by default. Consumers get encryption and tagging without knowing the details, and the platform team changes them in one place.

Do not wrap a single resource just to rename its arguments, and do not build one component with a flag for every case. If callers need most of the underlying options, they are better served by the raw resources.

Components sit between copy and paste and a full provider: they need no plugin development, appear as one named unit in previews, and evolve with ordinary code review.
== how
A component is a class extending `pulumi.ComponentResource`. Its constructor calls `super().__init__` with a type token such as `acme:storage:SecureBucket`, creates child resources with `parent=self`, and finishes with `register_outputs`.

The component itself creates nothing in the cloud. It is a node in the resource tree that appears in state and previews. The parent relationship becomes part of each child's URN, so moving an existing resource into a component changes its identity. An `aliases` entry tells the engine that the new URN and the old one are the same thing.

Options such as `providers` and `protect` given to the component are inherited by children.

| Reuse mechanism | Shared as | Callable from |
|---|---|---|
| Helper function | Source file | Same language |
| Component in a library | Language package | Same language |
| Multi-language component package | Pulumi package | Several languages |
| Template | Starting project | Copied once |

> [!GOTCHA] Forgetting `parent=self` still deploys correctly, which hides the bug. Children show at the top level, do not inherit the component's provider, and a later fix to add the parent replaces them unless aliased.
== diagram map | Inside a SecureBucket component | SecureBucket
Bucket :: the storage itself
Public access block :: denies public ACLs and policies
Versioning :: keeps overwritten objects
Outputs :: name and ARN for callers
== walkthrough
Define the component, use it, then move an existing bucket under it without replacement.
== example The component
```python
import pulumi
import pulumi_aws as aws

class SecureBucket(pulumi.ComponentResource):
    def __init__(self, name: str, owner: str, opts: pulumi.ResourceOptions = None):
        super().__init__("acme:storage:SecureBucket", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)

        bucket = aws.s3.Bucket(f"{name}-bucket", tags={"owner": owner}, opts=child)
        aws.s3.BucketPublicAccessBlock(
            f"{name}-pab", bucket=bucket.id,
            block_public_acls=True, block_public_policy=True,
            ignore_public_acls=True, restrict_public_buckets=True,
            opts=child)
        aws.s3.BucketVersioning(
            f"{name}-ver", bucket=bucket.id,
            versioning_configuration={"status": "Enabled"}, opts=child)

        self.bucket_name = bucket.id
        self.arn = bucket.arn
        self.register_outputs({"bucket_name": self.bucket_name, "arn": self.arn})
```
== example Use it and read the tree
```bash
$ pulumi preview
     Type                                    Name        Plan
 +   pulumi:pulumi:Stack                     shop-dev    create
 +   └─ acme:storage:SecureBucket            logs        create
 +      ├─ aws:s3:Bucket                     logs-bucket  create
 +      ├─ aws:s3:BucketPublicAccessBlock    logs-pab    create
 +      └─ aws:s3:BucketVersioning           logs-ver    create
```
== example Adopt an existing top-level bucket into the component
The old resource was declared as `logs-bucket` directly in the stack. The alias names that former parent.
```python
old = pulumi.Alias(parent=pulumi.ROOT_STACK_RESOURCE)
bucket = aws.s3.Bucket(f"{name}-bucket", tags={"owner": owner},
                       opts=pulumi.ResourceOptions(parent=self, aliases=[old]))
```
== fail Refactoring into a component plans delete and create
cause: The URN changed because the resource gained a parent or a new logical name, and no alias links old and new.
fix: Add `aliases` describing the previous parent or name, and keep approving nothing until the preview shows no replacements.
check: pulumi preview --diff
```output
 -  aws:s3/bucket:Bucket: (delete)
 +  aws:s3/bucket:Bucket: (create)
```
== fail Second instance of the component fails with a duplicate URN
cause: Child logical names are constants such as `"bucket"` instead of being derived from the component name.
fix: Prefix every child name with `name`, as in `f"{name}-bucket"`.
check: pulumi preview
```output
error: Duplicate resource URN 'urn:pulumi:dev::shop::acme:storage:SecureBucket$aws:s3/bucket:Bucket::bucket'; try giving it a unique name
```
== fail Children deploy to the wrong region
cause: A provider was passed to the component with `providers`, but children lack `parent=self` and fall back to the default provider.
fix: Parent every child to the component so provider options are inherited.
check: pulumi stack --show-urns
```output
    ├─ aws:s3/bucket:Bucket  logs-bucket
    │     URN: urn:pulumi:dev::shop::aws:s3/bucket:Bucket::logs-bucket
```
== practice
Deploy a plain bucket with a logical name of your choice, then move it into `SecureBucket` using an alias. The task passes when `pulumi preview` shows creates only for the new public access block and versioning and no replace or delete for the bucket, and the bucket's physical name is unchanged after `up`.
== real
Platform teams publish components from an internal package index with semantic versions. The hard part is change management: altering a child's name or type in a new version can replace resources in every consumer, so releases need aliases and a changelog that says when a preview will not be empty. Test a new version against a stack deployed with the old one, not only against an empty stack.
== takeaways
- A component groups resources; it creates nothing by itself.
- Always set `parent=self` and derive child names from the component name.
- Aliases preserve identity across refactors.
- Keep the interface small and opinionated.

> [!TIP] Before releasing a component version, deploy the previous version, upgrade and preview. The diff you see is what your users will see.
== quiz
? What does a ComponentResource create in the cloud by itself?
+ Nothing; only its child resources create things
- A resource group or stack to hold its children
- A tag on every child with the component's name
- A separate state file for the grouped resources
= It is a logical node in the tree.
? Why can moving a resource into a component cause replacement?
+ The parent becomes part of the URN, so identity changes
- Components force all children to use new physical names
- Child resources cannot be updated, only recreated
- The provider version is reset inside every component
= Without an alias the engine sees two different resources.
? What prevents that replacement?
+ An alias describing the previous name or parent
- A `depends_on` pointing at the component itself
- Setting `protect=True` on the new declaration
- Running `pulumi cancel` before the next update
= Aliases map old URNs to new ones.
? Two instances of a component collide on URN. What is wrong?
+ Child names are fixed strings not including the instance name
- A component class can only be instantiated once per stack
- The type token must be unique for every single instance
- `register_outputs` was called before the children existed
= Children need unique names per instance.
? When is a component a poor idea?
+ When callers need nearly every option of the raw resources
- When several services repeat the same group of settings
- When encryption must be enforced without caller effort
- When a standard tag set should be applied consistently
= A pass-through wrapper adds indirection without value.

@@ pulumi-iac-zero-hero-m05-policy-and-testing
summary: Test Pulumi programs with mocks and block non-compliant resources with policy packs before they exist.
minutes: 45
== overview
A preview shows what will change, but it relies on a human noticing that a bucket is public or a database unencrypted. Tests and policies automate that reading.

They answer different questions. Unit tests check that your program declares what you intend, fast and without cloud access. Policy as code checks every resource against organisational rules, whoever wrote the program. Integration tests deploy for real and probe the result.

Do not unit test that a provider does its job, or restate every property in a test. Test decisions your code makes, and write policies only for rules you are prepared to enforce.

The payoff is earlier feedback: a mistake found on a developer's machine or in a preview costs a minute, while the same mistake found in an audit costs a migration.
== how
Unit tests replace the engine with mocks via `pulumi.runtime.set_mocks`. Resource registrations are answered by your mock, which returns a fake ID and echoes the inputs. Mocks must be set before the module that declares resources is imported. Assertions on Outputs happen inside `apply`, with the test decorated by `pulumi.runtime.test`.

A policy pack is a separate project using `pulumi_policy`. Resource policies inspect one resource's inputs during preview and update; stack policies see all resources together. Enforcement is `advisory` (warn), `mandatory` (block), `remediate` or `disabled`. Run a local pack with `--policy-pack`; Pulumi Cloud can apply packs to stacks through policy groups. Pulumi now calls the feature Pulumi Policies (formerly CrossGuard).

| Check | Needs cloud | Catches |
|---|---|---|
| Unit test with mocks | No | Wrong logic in your program |
| Policy pack | Preview credentials | Rule violations in any program |
| Integration test | Yes | Behaviour of the real system |

> [!GOTCHA] Policy properties use the provider's camelCase names (`serverSideEncryption`, `publiclyAccessible`) even in a Python pack. A snake_case lookup returns nothing and the policy silently passes everything or fails everything.
== diagram layers | Checks before and after deployment
Unit tests :: seconds, run on every commit
Policy on preview :: blocks bad resources before creation
Deploy :: only compliant plans are applied
Integration test :: probes the running result
== walkthrough
A program, a mocked test for its tagging rule, and a policy that rejects publicly readable ACLs.
== example Unit test with mocks
`infra.py` declares `bucket = aws.s3.Bucket("data", tags={"owner": "data-team"})`.
```python
import pulumi

class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args):
        return [f"{args.name}-id", args.inputs]

    def call(self, args):
        return {}

pulumi.runtime.set_mocks(Mocks(), preview=False)

import infra  # must come after set_mocks

@pulumi.runtime.test
def test_bucket_has_owner():
    def check(tags):
        assert tags and "owner" in tags
    return infra.bucket.tags.apply(check)
```
== example Run it
```bash
$ python -m pytest -q
.                                                                        [100%]
1 passed in 0.84s
```
== example A policy pack rule and its effect
The output is from `pulumi preview --policy-pack ../policy` run in the infrastructure project.
```python
from pulumi_policy import (EnforcementLevel, PolicyPack,
                           ResourceValidationPolicy)

def no_public_acl(args, report_violation):
    if args.resource_type == "aws:s3/bucketAcl:BucketAcl":
        if str(args.props.get("acl", "")).startswith("public-"):
            report_violation("Bucket ACLs must not grant public access.")

PolicyPack("acme-guardrails", policies=[
    ResourceValidationPolicy(
        name="s3-no-public-acl",
        description="Forbids public S3 bucket ACLs.",
        enforcement_level=EnforcementLevel.MANDATORY,
        validate=no_public_acl),
])
```
```output
...
    [mandatory]  s3-no-public-acl  (aws:s3/bucketAcl:BucketAcl: web-acl)
    Forbids public S3 bucket ACLs.
    Bucket ACLs must not grant public access.
```
== fail Unit test makes real provider calls or fails on missing credentials
cause: The resource module was imported before `set_mocks`, so its registrations did not go to the mock.
fix: Move the import below the `set_mocks` call, or set mocks in `conftest.py` which loads first.
check: grep -n -E "set_mocks|^import infra" tests/test_infra.py
```output
3:import infra
12:pulumi.runtime.set_mocks(Mocks(), preview=False)
```
== fail A test passes even though the assertion is wrong
cause: The test did not return the Output, so it finished before the `apply` callback ran.
fix: Return the result of `apply` from a function decorated with `@pulumi.runtime.test`.
check: grep -n -B2 "apply(check)" tests/test_infra.py
```output
21-def test_bucket_has_owner():
22-    infra.bucket.tags.apply(check)
```
== fail Policy never reports although a violating resource exists
cause: The rule matches the wrong type token or a property name that does not exist, often a snake_case spelling.
fix: Print the URNs to get the exact type token and use the provider's camelCase property names.
check: pulumi stack --show-urns
```output
    └─ aws:s3/bucketAcl:BucketAcl  web-acl
```
== practice
Write a policy that requires an `owner` tag on `aws:s3/bucket:Bucket`. Prove it both ways: a preview of a bucket without the tag must fail with a non-zero exit status, and after adding the tag it must succeed. Add a unit test for the same rule in your program and break it once to see it fail.
== real
Organisations introduce policies as advisory, measure violations, fix the existing ones and then switch to mandatory. Turning on mandatory rules on day one blocks unrelated urgent changes and leads to the pack being disabled. Version the pack and test policies like any code. Policies see only what Pulumi manages, so console-made resources need cloud-side controls as well.
== takeaways
- Unit tests check your logic; policies check everyone's resources.
- Set mocks before importing the code under test.
- Return the Output from the test or the assertion may never run.
- Always prove a new policy by making it fail once.

> [!TIP] Put the reason and the fix in the violation message. "Set server_side_encryption" saves a ticket to the platform team.
== quiz
? Why set mocks before importing the infrastructure module?
+ Importing it registers resources immediately
- Python refuses to import mocked modules later
- Mocks only apply to the first file in a folder
- The provider plugin caches the first import
= Declarations run at import time.
? A mandatory policy is violated during `pulumi up`. What happens?
+ The violation blocks the operation
- The resource is created and tagged as invalid
- Only a warning is printed and work continues
- The stack is destroyed to restore compliance
= Mandatory means the change does not proceed.
? Your test always passes, even with `assert False` in the callback. Why?
+ The test did not wait on the Output it applied to
- Assertions are disabled inside Pulumi programs
- Mocks convert failing assertions into warnings
- `apply` callbacks run only during real updates
= Return it so the runner awaits it.
? Which check can catch a violation in another team's program?
+ A policy pack enforced on their stack
- A unit test in your own repository
- A helper function in your component
- A README describing the naming rules
= Policies evaluate resources independently of the program.
? What can a policy pack not see?
+ Resources created by hand outside Pulumi
- Resources created inside a component
- Inputs of resources during a preview
- Resources declared in TypeScript programs
= It evaluates what Pulumi manages; packs work across languages.

@@ pulumi-iac-zero-hero-m06-ci-cd-integration
summary: Preview on pull requests and deploy on merge with short-lived credentials and no interactive prompts.
minutes: 40
== overview
Running `pulumi up` from laptops means the applied code may never have been reviewed, and everyone needs production credentials. A pipeline fixes both: the preview is posted on the pull request, and only the merged commit is applied by a controlled identity.

This gives an audit trail and repeatability. It also requires care, because an automated `--yes` removes the last human pause.

Keep manual approval in front of production, and do not let pull requests from untrusted forks run previews with real credentials: a Pulumi program is arbitrary code and runs during preview.

The pipeline also becomes the only place that needs write access, so people can keep read-only roles for daily work and investigation. That shrinks what a stolen laptop or leaked developer key can change.
== how
CI needs access to the backend and to the cloud. For Pulumi Cloud that is an access token, ideally obtained by exchanging the CI system's OIDC token; for cloud providers use role assumption through OIDC. Self-managed backends need storage access plus the secrets passphrase or KMS permission.

Commands run non-interactively: `preview` on pull requests, `up --yes` on the main branch, with `--stack` given explicitly. `--expect-no-changes` makes the command fail if anything would change, useful for verification. Concurrent updates of one stack are rejected, so serialise jobs per stack.

| Stage | Command | Credentials |
|---|---|---|
| Pull request | `pulumi preview` | Read-only cloud role |
| Merge | `pulumi up --yes` | Deploy role |
| Scheduled | `pulumi preview --refresh --expect-no-changes` | Read-only role |
| Teardown of previews | `pulumi destroy --yes` | Deploy role |

> [!GOTCHA] The preview on the pull request was computed against yesterday's base and state. If main or the cloud changed since, the merge applies something else. Require an up to date branch, or preview again in the deploy job before approval.
== diagram flow | A change from branch to production
Pull request :: tests and preview posted for review
Review :: humans read the planned changes
Merge :: main branch is the only deploy source
Approval :: protected environment gates prod
Update :: pipeline identity applies the stack
== walkthrough
A workflow with separate preview and deploy behaviour, and a verification command that fails on unexpected change.
== example GitHub Actions workflow
```yaml
name: infra
on:
  pull_request:
  push:
    branches: [main]
permissions:
  id-token: write
  contents: read
  pull-requests: write
concurrency:
  group: infra-prod
  cancel-in-progress: false
jobs:
  pulumi:
    runs-on: ubuntu-latest
    environment: ${{ github.event_name == 'push' && 'production' || 'preview' }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_ROLE_ARN }}
          aws-region: us-east-1
      - uses: pulumi/actions@v6
        with:
          command: ${{ github.event_name == 'push' && 'up' || 'preview' }}
          stack-name: acme/shop/prod
          comment-on-pr: true
        env:
          PULUMI_ACCESS_TOKEN: ${{ secrets.PULUMI_ACCESS_TOKEN }}
```
Set `AWS_ROLE_ARN` per GitHub environment so previews get a read-only role.
== example Verify nothing is left to change
```bash
$ pulumi preview --stack acme/shop/prod --expect-no-changes --non-interactive
...
Resources:
    ~ 1 to update
    23 unchanged

error: no changes were expected but changes were proposed
```
== fail "PULUMI_ACCESS_TOKEN must be set for login during non-interactive CLI sessions"
cause: The token is missing from the step environment, often because secrets are not exposed to fork pull requests or the secret is scoped to another environment.
fix: Provide the token to that job and environment. Keep fork previews disabled rather than loosening secret access.
check: test -n "$PULUMI_ACCESS_TOKEN" && echo set || echo missing
```output
missing
```
== fail "[409] Conflict: Another update is currently in progress"
cause: Two jobs, or a person and a job, update the same stack at once. A cancelled job may also leave the update marked as running.
fix: Add a concurrency group per stack. Cancel a stale update with `pulumi cancel` only after confirming nothing is running.
check: pulumi stack history --stack acme/shop/prod --page-size 1
```output
Version: 41
UpdateKind: update
Status: in-progress
...
```
== fail "passphrase must be set with PULUMI_CONFIG_PASSPHRASE or PULUMI_CONFIG_PASSPHRASE_FILE environment variables"
cause: The stack uses the passphrase secrets provider and the runner has no passphrase, so encrypted config cannot be read.
fix: Supply it from the CI secret store, or move the stack to a KMS secrets provider and grant the pipeline role.
check: grep -E "encryptionsalt|secretsprovider" Pulumi.prod.yaml
```output
encryptionsalt: v1:Y2FmZWJhYmU=:v1:...
```
== practice
Set up the workflow in a sandbox with a dev stack. Open a pull request that adds a tag and confirm the preview comment shows one update. Merge it and confirm the update ran once. Then run the verification command above against the stack: it passes when it exits zero.
== real
Larger teams deploy many stacks in dependency order, network before services, and keep one pipeline definition parameterised by stack. Self-hosted or Pulumi-hosted deployment runners replace ad hoc jobs when private network access is needed. The common incident is an unexpected replacement approved by habit, so some teams fail the preview job automatically when it contains deletes of stateful types, and use `protect` on databases.
== takeaways
- Preview on pull request, apply from main only.
- A preview executes code, so treat fork pull requests as hostile.
- Serialise updates per stack.
- `--expect-no-changes` turns a preview into an assertion.

> [!TIP] Mark stateful resources with `protect=True`. An automated run then stops with an error instead of deleting them.
== quiz
? Why should untrusted fork pull requests not get cloud credentials for preview?
+ The program is arbitrary code that runs during preview
- Previews always apply a small part of the changes
- Forked repositories cannot install provider plugins
- The preview comment would be hidden from reviewers
= Code execution plus credentials is enough to do damage.
? The merged update differs from the reviewed preview. What explains it?
+ Base code or cloud state changed between preview and merge
- `pulumi up` ignores the program and replays old state
- Pull request previews always omit update operations
- CI runners reorder resources in a random sequence
= A preview is a point-in-time comparison.
? What does `--expect-no-changes` do?
+ Returns an error if any change is proposed
- Hides unchanged resources from the output
- Applies changes without showing a preview
- Prevents all future changes to the stack
= It is an assertion for pipelines.
? How do you avoid two jobs updating the same stack?
+ A CI concurrency group keyed by the stack
- A longer timeout on each individual job
- Passing `--yes` to the first job only
- Using a new stack name for every commit
= Serialise at the pipeline level.
? A job fails asking for a passphrase. What does it indicate?
+ The stack encrypts secrets with the passphrase provider
- The AWS role requires a password to be assumed
- The Git checkout step needs an SSH passphrase
- Pulumi Cloud login expired during the preview
= Config decryption needs the passphrase.

@@ pulumi-iac-zero-hero-m07-secrets-management
summary: Keep secret values encrypted in config and state, choose a secrets provider and avoid leaking them through outputs.
minutes: 40
== overview
Infrastructure needs passwords, API keys and tokens, and infrastructure tools record what they create. Without care, a database password ends up readable in Git or in state.

Pulumi treats secretness as a property of a value. A secret is encrypted in the stack config file and in state, masked in console output, and remains secret in values derived from it.

This protects storage and display, not use: your program and the providers see plaintext, and so does anyone who may run updates. Where possible, do not let Pulumi hold the secret at all. Let the cloud generate and keep it, and pass around only a reference.

The questions to answer for every sensitive value are where it is stored, who can decrypt it and how it will be rotated when someone leaves or a log leaks.
== how
Each stack has a secrets provider that wraps a data encryption key: the Pulumi Cloud service (default), a passphrase, or a key in AWS KMS, Azure Key Vault, Google Cloud KMS or HashiCorp Vault. The wrapped key or salt is recorded in the stack file, and `pulumi config set --secret` stores `secure:` ciphertext.

In code, `config.require_secret` returns a secret Output. Anything derived with `apply` or `concat` is secret too. `Output.secret` marks a value you created, and `additional_secret_outputs` marks provider outputs.

Pulumi ESC can supply secrets and short-lived cloud credentials from named environments that a stack imports in its config file.

| Secrets provider | Who can decrypt | Main duty |
|---|---|---|
| Pulumi Cloud | Stack members with access | Manage access in the service |
| Passphrase | Anyone holding the phrase | Store and rotate it |
| Cloud KMS | Principals allowed on the key | Key policy and audit |

> [!GOTCHA] `apply` receives the plaintext. Printing it, writing it to a file or using it in a logical resource name inside the callback leaks it, and Pulumi cannot mask what you transformed yourself.
== diagram flow | Life of a database password
Config set :: encrypted by the stack's secrets provider
Program :: read as a secret Output
Provider :: receives plaintext to create the database
State :: stored as ciphertext
Console :: shown as a masked value
== walkthrough
Set a secret, use it, check that it stays masked, then change the encryption provider.
== example Store and inspect a secret
```bash
$ pulumi config set --secret dbPassword 'example-only-password'
$ cat Pulumi.dev.yaml
encryptionsalt: v1:Y2FmZWJhYmU=:v1:...
config:
  aws:region: us-east-1
  shop:dbPassword:
    secure: v1:8Qy3...
$ pulumi config
KEY         VALUE
aws:region  us-east-1
dbPassword  [secret]
```
== example Use it, or better, let AWS hold it
The first database receives your secret. The second asks RDS to generate and keep the password in Secrets Manager, so Pulumi never sees it.
```python
import pulumi
import pulumi_aws as aws

config = pulumi.Config()

aws.rds.Instance("orders", engine="postgres", instance_class="db.t4g.micro",
                 allocated_storage=20, username="app",
                 password=config.require_secret("dbPassword"),
                 skip_final_snapshot=True)

managed = aws.rds.Instance("billing", engine="postgres", instance_class="db.t4g.micro",
                           allocated_storage=20, username="app",
                           manage_master_user_password=True,
                           skip_final_snapshot=True)
pulumi.export("billing_secret_arn", managed.master_user_secrets[0].secret_arn)
```
== example Move the stack to a KMS key
```bash
$ pulumi stack change-secrets-provider "awskms://alias/pulumi-secrets?region=us-east-1"
Migrating old configuration and state to new secrets provider
```
== fail "incorrect passphrase"
cause: The passphrase in the environment is not the one that encrypted this stack. Different stacks may use different ones.
fix: Set the correct `PULUMI_CONFIG_PASSPHRASE` for that stack. A lost passphrase cannot be recovered: the secret values must be set again.
check: pulumi config get dbPassword --stack dev
```output
error: incorrect passphrase
```
== fail A password appears in plain text in stack outputs
cause: The value never carried secretness, for instance it was read with `config.require` or produced by your own code.
fix: Read it with `require_secret`, or wrap it with `pulumi.Output.secret`, update the stack, then rotate the exposed value.
check: pulumi stack output
```output
Current stack outputs (1):
    OUTPUT    VALUE
    conn_str  postgres://app:example-only-password@db.internal/orders
```
== fail CI cannot decrypt after moving to KMS
cause: The pipeline role lacks permission on the KMS key, or the key policy does not allow it.
fix: Grant `kms:Encrypt`, `kms:Decrypt` and `kms:GenerateDataKey` on that key to the role.
check: aws kms describe-key --key-id alias/pulumi-secrets
```output
An error occurred (AccessDeniedException) when calling the DescribeKey operation: ...
```
== practice
Set a throwaway secret, export a string built from it with `Output.concat`, and run `up`. Verify that `pulumi stack output` shows `[secret]`, that `--show-secrets` reveals it, and that `pulumi stack export | grep` for the plain value finds nothing.
== real
Teams move from passphrases to KMS or the service so that access follows identities and can be revoked when someone leaves. Rotating the wrapping key does not rotate the passwords themselves. ESC or a cloud secret manager keeps one source for values shared by many stacks, at the cost of another dependency at deploy time. State access still matters: anyone who can update the stack can decrypt it.
== takeaways
- Secretness travels with derived Outputs but not with your side effects.
- Ciphertext in Git is acceptable only if decryption access is controlled.
- Prefer cloud-generated secrets that Pulumi never holds.
- After an exposure, rotate the value; re-encrypting is not enough.

> [!TIP] Run `pulumi stack output` without `--show-secrets` in review and CI, and treat any readable credential there as a bug.
== quiz
? You export `Output.concat("pw=", secret_value)`. How is it displayed?
+ As a secret, because it derives from a secret
- In plain text, because concat creates a new value
- Only the literal prefix, with the rest removed
- It cannot be exported and the update fails
= Secretness propagates.
? Who can read a secret in a passphrase-encrypted stack?
+ Anyone with the state or config file and the passphrase
- Only the user who first ran `pulumi config set`
- Only the cloud provider that receives the value
- Nobody, since the value is hashed rather than encrypted
= It is symmetric encryption from the phrase.
? Where is plaintext still visible by design?
+ Inside your program's `apply` callbacks and providers
- In the `secure:` entry committed in the stack file
- In the default `pulumi stack output` console listing
- In the state file stored in the backend
= Using a value requires decrypting it.
? A password was printed by a debugging line in CI. What is the fix?
+ Rotate the password and remove the print
- Change the stack's secrets provider
- Delete the Pulumi stack history
- Rename the config key that holds it
= The value is already disclosed.
? What does `manage_master_user_password` achieve?
+ RDS generates and stores the password outside your program
- Pulumi generates a password and hides it in the state
- The database accepts connections without any password
- The password is copied into the stack config file
= There is nothing for your code or config to leak.

@@ pulumi-iac-zero-hero-m08-multi-cloud-patterns
summary: Use explicit providers for regions, accounts and clouds, and decide what should and should not be abstracted.
minutes: 45
== overview
One Pulumi program can manage resources in several AWS regions and accounts, in Azure, in Google Cloud and inside Kubernetes clusters it has just created. Each target is reached through a provider, a configured plugin instance.

This helps when a feature spans platforms: DNS in one cloud pointing at compute in another, or the same baseline in twelve regions. Outputs flow between them like any other dependency.

It does not make clouds interchangeable. A "generic bucket" abstraction ends up exposing the weakest common set of features. If nothing connects the pieces, separate stacks per cloud are safer, because one provider outage or expired credential then blocks only its own deployments. Decide that split early, because moving resources between stacks later is careful and slow work.
== how
Without configuration, each package uses a default provider built from stack config such as `aws:region`. You can create explicit ones, `aws.Provider("dr", region="us-west-2")`, and pass them with `opts=ResourceOptions(provider=dr)`, or `providers=[...]` on a component so children inherit them.

Each provider instance is itself recorded in state, and each resource remembers which one manages it. Credentials come from each cloud's usual chain. Changing a resource's region through its provider is a replacement, since the resource cannot move.

Disabling default providers forces every resource to name one, which prevents accidental deployment into whatever region the shell points at.

| Pattern | Use when | Cost |
|---|---|---|
| One stack, many providers | Resources depend on each other | All credentials needed together |
| One stack per cloud | Independent lifecycles | Wiring via stack references |
| Component per cloud, same interface | Same need on each platform | Several implementations to keep |

> [!GOTCHA] A Kubernetes resource declared without an explicit provider goes to the current kubeconfig context. On an engineer's laptop that may be production.
== diagram map | Providers in one program | Stack
Default AWS :: primary region from stack config
AWS dr :: explicit provider for the recovery region
Google :: explicit project and region
Kubernetes :: built from the new cluster's kubeconfig
== walkthrough
Two regions of AWS, a Google bucket for an off-platform copy, and a guard against implicit providers.
== example Explicit providers
```python
import pulumi
import pulumi_aws as aws
import pulumi_gcp as gcp

primary = aws.Provider("primary", region="us-east-1")
dr = aws.Provider("dr", region="us-west-2")
google = gcp.Provider("google", project="acme-backup", region="europe-west1")

for name, provider in [("primary", primary), ("dr", dr)]:
    aws.s3.Bucket(f"backup-{name}", opts=pulumi.ResourceOptions(provider=provider))

gcp.storage.Bucket("backup-offsite", location="EU",
                   uniform_bucket_level_access=True,
                   opts=pulumi.ResourceOptions(provider=google))
```
== example Forbid default providers for the stack
```bash
$ pulumi config set --path 'pulumi:disable-default-providers[0]' '*'
$ pulumi preview
...
error: Default provider for 'aws' disabled. 'urn:pulumi:dev::shop::aws:sqs/queue:Queue::jobs' must use an explicit provider.
```
== example See which provider manages what
```bash
$ pulumi stack export | jq -r '.deployment.resources[] | select(.type=="aws:s3/bucket:Bucket") | .provider | split("::")[-2]'
primary
dr
```
== fail Resources appear in the wrong region
cause: They were declared without a provider option and used the default, driven by stack config or environment variables.
fix: Pass the explicit provider, or disable default providers. Expect a replacement for resources that must move, and plan the data migration first.
check: pulumi config get aws:region
```output
us-east-2
```
== fail Preview fails for every resource because one cloud's login expired
cause: All providers in a stack are configured during the run, so one broken credential blocks the whole update.
fix: Renew that credential, or split independent clouds into separate stacks.
check: gcloud auth application-default print-access-token
```output
ERROR: (gcloud.auth.application-default.print-access-token) Reauthentication failed. ...
```
== fail Removing a region from the list fails or orphans resources
cause: The provider declaration was deleted together with its resources, or credentials for that region are gone, so the engine has trouble deleting what the provider managed.
fix: Remove the resources and apply while the provider still exists and has access, then remove the provider in a second change.
check: pulumi preview --diff
```output
 -  aws:s3/bucket:Bucket: (delete)
```
== practice
Deploy buckets to two AWS regions with explicit providers and disable defaults. Confirm with `aws s3api get-bucket-location` that they are where intended, then add a resource without a provider and see the preview refuse it. Clean up by removing the second region's resources first and its provider second.
== real
Multi-account is far more common than multi-cloud: explicit providers that assume a role in each account, created from a list. Teams keep the list in config and one component per baseline. The trade-off is blast radius. A single stack over thirty accounts is slow and one failure marks the run failed, so many organisations use one stack per account driven by the same program.
== takeaways
- A provider is a configured target; resources remember theirs.
- Moving between regions means replacement, not update.
- Disable default providers where mistakes are expensive.
- Split stacks when clouds do not depend on each other.

> [!TIP] Name providers after their purpose ("dr", "shared-services") and not after the region string, so changing the region does not also rename the provider.
== quiz
? What does an explicit provider control?
+ Where and with which credentials its resources are managed
- The programming language used to declare the resources
- The backend where the stack's state is going to be stored
- The order in which independent resources are created
= It is a configured plugin instance.
? A resource is moved from the us-east-1 provider to the us-west-2 one. Expected plan?
+ Replacement of the resource
- An in-place update of its region
- No change, since state holds the ID
- An automatic copy of the data across
= Regional resources cannot be relocated.
? Why can one expired Google credential block AWS changes?
+ The same stack run configures all its providers
- AWS validates Google credentials for each update
- State for both clouds is locked by Google tokens
- Pulumi orders all Google resources before AWS ones
= Separate stacks isolate that failure.
? Where does a Kubernetes resource go with no explicit provider?
+ To the current kubeconfig context
- To the cluster created most recently
- Nowhere, the preview always fails
- To every cluster listed in the kubeconfig
= The default provider follows the ambient context.
? When is a "generic bucket" abstraction over clouds a weak idea?
+ When callers need features specific to one cloud
- When providers are passed to a component resource
- When each cloud has its own separate credentials
- When outputs from one cloud feed into another one
= It reduces everything to the common subset.

@@ pulumi-iac-zero-hero-m09-drift-and-refresh
summary: Detect changes made outside Pulumi, decide whether to revert or adopt them, and avoid refreshes that forget resources.
minutes: 45
== overview
State says what Pulumi last saw. The cloud says what is true now. Drift is the gap: a rule added during an incident, an instance type changed in the console, a queue deleted by a script.

Unnoticed drift bites later, when an unrelated deployment silently reverts an emergency fix, or an update fails on a resource that is gone.

Refresh reads reality into state. It does not decide who was right. For every difference someone must choose: put the cloud back to the code, or change the code to accept the new reality. Not every difference is a problem, since autoscalers and managed services change values on purpose.

The goal is that code, state and cloud agree, and that any disagreement is found on your schedule instead of in the middle of a release.
== how
A normal `preview` compares your program with state and does not necessarily read the cloud, so drift can be invisible to it. `pulumi refresh` asks each provider to read every resource and updates state: changed values are recorded, deleted resources are removed from state. It changes no cloud resources.

After a refresh, `preview` shows how the program differs from reality, and `up` would enforce the code. `--refresh` on `preview` or `up` performs both in one run. `refresh --preview-only` shows drift without saving it.

`ignore_changes` tells the engine to keep the existing value for listed properties, for fields owned by something else.

| Finding | Meaning | Usual action |
|---|---|---|
| Refresh shows update | Value changed outside | Revert with `up` or edit code |
| Refresh shows delete | Resource gone | `up` recreates, or remove code |
| Preview diff after refresh | Code disagrees with reality | Choose a side deliberately |
| Nothing | Managed resources match | No action |

> [!GOTCHA] A refresh run with credentials or provider settings pointing at the wrong account can report resources as deleted and drop them from state. Read the refresh summary before confirming; never add `--yes` to it casually.
== diagram flow | Handling one drifted resource
Detect :: refresh preview on a schedule
Investigate :: find who changed it and why
Decide :: revert the cloud or update the code
Apply :: run up so code, state and cloud agree
== walkthrough
Detect a manual security group change, see what an update would do, and exempt a value owned by autoscaling.
== example Look for drift without saving it
```bash
$ pulumi refresh --preview-only --stack prod
Previewing refresh (prod)

     Type                      Name       Plan       Info
     pulumi:pulumi:Stack       shop-prod
 ~   └─ aws:ec2:SecurityGroup  api        update     [diff: ~ingress]

Resources:
    ~ 1 to update
    23 unchanged
```
== example See what enforcing the code would undo
```bash
$ pulumi preview --refresh --diff --stack prod
...
    ~ aws:ec2/securityGroup:SecurityGroup: (update)
        [id=sg-0aaa1111bbbb2222c]
      ~ ingress: [
          - [1]: {
                  - cidrBlocks: ["198.51.100.7/32"]
                  - fromPort  : 22
                  - protocol  : "tcp"
                  - toPort    : 22
                }
        ]
```
== example Leave the autoscaled count alone
```python
service = aws.ecs.Service(
    "api", cluster=cluster.arn, task_definition=task.arn, desired_count=2,
    opts=pulumi.ResourceOptions(ignore_changes=["desiredCount"]))
```
== fail An emergency fix disappears after an unrelated deploy
cause: The change was made in the console and never brought into code; the next update that touched the resource with fresh state restored the declared settings.
fix: Add the change to the program in the incident follow-up. Run scheduled drift checks so it is noticed before the next deploy.
check: pulumi preview --refresh --expect-no-changes --stack prod
```output
error: no changes were expected but changes were proposed
```
== fail Update fails because a resource in state no longer exists
cause: It was deleted outside Pulumi and state still holds its ID, so the engine tries to modify something that is not there.
fix: Run `pulumi refresh` to remove it from state, then `pulumi up` to recreate it if it is still wanted.
check: aws sqs get-queue-url --queue-name orders-1a2b3c4
```output
An error occurred (AWS.SimpleQueueService.NonExistentQueue) when calling the GetQueueUrl operation: The specified queue does not exist.
```
== fail Refresh proposes deleting many resources at once
cause: The run uses another account, region or expired identity, so reads come back empty or not found.
fix: Answer no. Check the caller identity and provider config, then refresh again. If it was already saved, restore the previous state and repeat.
check: aws sts get-caller-identity --query Account --output text
```output
999999999999
```
== practice
In a sandbox, add an ingress rule to a Pulumi-managed security group from the console. Detect it with `refresh --preview-only`, then resolve it twice: once by reverting with `up --refresh`, and once by adding the rule to code. Each path passes when a following `preview --refresh --expect-no-changes` exits zero.
== real
Teams run a nightly job per production stack that previews with refresh and alerts on differences; Pulumi Cloud Deployments offers scheduled drift detection for the same purpose. Noise kills it, so known owners such as autoscalers get `ignore_changes`, reviewed like any exception. Drift checks cannot see resources Pulumi never managed, which needs cloud inventory tooling.
== takeaways
- Preview alone may not read the cloud; add `--refresh` to check reality.
- Refresh edits state only, and deletion from state needs care.
- Every drift needs a decision, recorded in code.
- `ignore_changes` is for values another system owns, not for silencing surprises.

> [!TIP] When you change something by hand during an incident, note the URN in the ticket. The follow-up code change then takes minutes.
== quiz
? What does `pulumi refresh` change?
+ The stack state, to match what providers report
- The cloud resources, to match the program
- The program source, to match the cloud
- The stack config file with new defaults
= It reads reality and records it.
? A refresh shows a deleted queue and you then run `up` with unchanged code. Result?
+ The queue is created again
- The queue stays deleted for good
- The update fails on the old ID
- The queue is restored with its messages
= Code still declares it; data is not restored.
? When is `ignore_changes` appropriate?
+ A property is legitimately managed by another system
- A replacement appears and you want the preview clean
- A colleague keeps editing rules by hand in the console
- A secret value should not be shown in the diff
= It documents shared ownership of one field.
? Refresh wants to remove 40 resources. What do you check first?
+ Which account and region the run is authenticated to
- Whether the Python virtual environment is active
- Whether logical names are still sorted alphabetically
- Whether the stack outputs are marked as secrets
= Wrong identity makes resources look missing.
? Why can a plain `preview` show no changes although drift exists?
+ It compares the program with recorded state
- It ignores every change made by human users
- It reads only resources tagged with the stack
- It runs against a cached copy of the program
= Without refresh, state may be out of date.

@@ pulumi-iac-zero-hero-m10-enterprise-iac-platforms
summary: Offer infrastructure as a service to many teams with templates, guardrails and the Automation API.
minutes: 45
== overview
At fifty teams the problem is no longer writing a program but keeping hundreds of stacks consistent, secure and owned. An infrastructure platform gives teams a paved road: templates and components to start from, policies that apply automatically, identities scoped per team and a place to see what exists.

Self-service is the goal. A developer asks for a service with a database and gets a compliant one without opening a ticket.

Avoid building a portal before the basics work. If there is no agreed component library or ownership model, a user interface only automates disorder. A few teams with shared conventions need templates and reviews, not a platform.

The platform's job is to make the compliant path the shortest one, so that teams choose it without being forced.
== how
The building blocks are components in a versioned library, project templates for `pulumi new`, policy packs attached to stacks, teams with role-based access in the backend, and ESC environments that hand out short-lived credentials.

The Automation API is the engine as a library: your service calls `up`, `preview`, `refresh` and `destroy` on stacks from code. Inline programs are functions passed to the workspace; local programs point at a directory. It still runs the Pulumi CLI underneath, so the runner needs it installed, and concurrent operations on one stack raise an error you must handle.

| Layer | Owner | Changes |
|---|---|---|
| Components and templates | Platform team | Versioned releases |
| Policies | Security with platform | Advisory first, then mandatory |
| Stacks | Product teams | Daily |
| Backend access | Platform team | On joiners and leavers |

> [!GOTCHA] An Automation API service that holds broad cloud credentials is a privileged application. Validate every user input that reaches resource names, regions or policy documents.
== diagram layers | Platform from request to resource
Request :: team chooses a supported service shape
Template and components :: standard resources and defaults
Policies :: organisation rules checked at preview
Automation :: runs the stack with a scoped identity
Inventory :: ownership and versions are recorded
== walkthrough
A small self-service script creates a stack per team, and a CLI query shows what the organisation has.
== example Provision a team environment from code
```python
from pulumi import automation as auto
import pulumi_aws as aws

def program():
    aws.sqs.Queue("jobs", message_retention_seconds=345600)

stack = auto.create_or_select_stack(
    stack_name="payments-dev", project_name="team-queues", program=program)
stack.set_config("aws:region", auto.ConfigValue(value="us-east-1"))

try:
    result = stack.up(on_output=print)
    print(result.summary.resource_changes)
except auto.ConcurrentUpdateError:
    print("another update is already running for payments-dev")
```
== example First run of the script
```bash
$ python provision.py
Updating (payments-dev)
...
Resources:
    + 2 created
...
{'create': 2}
```
== example List stacks across projects
```bash
$ pulumi stack ls --all
NAME                               LAST UPDATE   RESOURCE COUNT
acme/shop/prod                     2 hours ago   24
acme/team-queues/payments-dev      1 minute ago  2
acme/legacy-batch/prod             9 months ago  61
```
== fail Automation run fails because the CLI is not found
cause: The service image contains the Python SDK but not the Pulumi CLI, which the Automation API drives.
fix: Install a pinned CLI version in the image together with the provider plugins the programs need.
check: pulumi version
```output
zsh: command not found: pulumi
```
== fail Two requests for the same environment collide
cause: Both call `up` on one stack; the backend allows one operation at a time.
fix: Queue requests per stack and catch `ConcurrentUpdateError` to retry later instead of cancelling.
check: pulumi stack history --stack payments-dev --page-size 1
```output
Version: 3
UpdateKind: update
Status: in-progress
...
```
== fail Old stacks cannot be updated after a component release
cause: The new library version changed child names or a provider major version, so previews of long-untouched stacks show replacements.
fix: Release with aliases, pin library versions per stack, and upgrade stacks in waves with a preview that fails on replacement.
check: pip show acme-components | grep Version
```output
Version: 3.0.0
```
== practice
Turn the script into one that takes a team name argument, rejects anything not matching `^[a-z][a-z0-9-]{2,20}$`, and tags resources with it. Verify that two different names produce two stacks, a second run for one name reports everything unchanged, and an invalid name exits before any Pulumi call. Destroy both stacks afterwards.
== real
Platforms fail more on ownership than on technology: stacks created by people who left, templates forked and never updated, exceptions that never expire. Track last update, component version and owning team for every stack, and treat a stack untouched for months as a risk, since its providers age and its next change will be large. Offer an escape hatch with review, or teams will build outside the platform.
== takeaways
- Standardise components and ownership before building self-service.
- The Automation API runs real updates; treat its host as privileged.
- One stack allows one operation at a time.
- Upgrade libraries in waves and watch for replacements.

> [!TIP] Record the component library version as a stack tag or output. It makes "who is still on the old major" a query.
== quiz
? What is the Automation API?
+ The Pulumi engine operations callable from your own code
- A REST service that replaces all provider plugins
- A scheduler that reruns failed pipeline jobs nightly
- A converter from other IaC formats into Python code
= It drives stacks programmatically.
? The API runs on a minimal container and fails to start an update. Likely cause?
+ The Pulumi CLI is missing from the image
- Inline programs are not supported in Python
- Containers cannot reach a state backend
- The stack name contains a hyphen character
= The library shells out to the CLI.
? What should a service do on a concurrent update error?
+ Queue or retry later for that stack
- Cancel the running update at once
- Create a second stack with a suffix
- Delete the lock and continue writing
= Interrupting risks partial state.
? Why are long-untouched stacks a risk?
+ Accumulated version gaps make the next change large
- Pulumi deletes stacks that are not updated monthly
- State encryption expires after a period of inactivity
- Cloud providers remove resources from idle stacks
= Small frequent updates are easier to review.
? What should come before a self-service portal?
+ Agreed components, policies and ownership
- A custom provider for every cloud service
- A single stack shared by all the teams
- Removal of manual review from all changes
= Automation multiplies whatever standards exist.
