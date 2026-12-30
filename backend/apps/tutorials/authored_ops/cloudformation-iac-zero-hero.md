@@ cloudformation-iac-zero-hero-m01-templates-and-stacks
summary: Write a CloudFormation template, create a stack from it and follow the events when it succeeds or rolls back.
minutes: 30
== overview
CloudFormation is the AWS service that creates and manages resources from a template, a YAML or JSON description of what should exist. The running result is a stack: a group of resources that are created, updated and deleted together.

It solves the problem of hand-built environments that nobody can reproduce or remove cleanly. AWS itself keeps track of what belongs to the stack, so there is no state file for you to host, and a failed change is rolled back.

It manages AWS (plus registered third-party types), not other clouds. It is also a poor place for application data or one-off operational actions: a template describes lasting resources, not a script of steps. Deleting the stack removes its resources, so cleanup is as repeatable as creation.
== how
You send a template to the CloudFormation API. The service validates it, works out the order from references between resources, and calls each AWS service on your behalf, using your permissions or a service role. Every step is recorded as a stack event.

The stack remembers the template, parameter values and the physical ID of each logical resource. An update compares your new template with the previous one and acts on the differences. If something fails, CloudFormation rolls back to the last good configuration.

A template body passed directly in an API call is limited to 51,200 bytes; larger ones are uploaded to S3, up to 1 MB. A template can declare at most 500 resources.

| Template section | Purpose | Required |
|---|---|---|
| `Resources` | What to create | Yes |
| `Parameters` | Values supplied at deploy time | No |
| `Outputs` | Values to show or export | No |
| `Description` | Human explanation | No |

> [!GOTCHA] A stack whose very first creation fails ends in `ROLLBACK_COMPLETE`. It cannot be updated, only deleted and created again.
== diagram flow | Life of a stack
Template :: desired resources in YAML
Create :: resources made in dependency order
Update :: differences from the last template applied
Rollback :: failed changes are undone
Delete :: stack resources are removed
== walkthrough
A one-bucket template, a deployment with the `deploy` command, and a look at the events.
== example A first template
Save as `bucket.yaml`. `!Ref` on a bucket returns its name.
```yaml
AWSTemplateFormatVersion: "2010-09-09"
Description: Private bucket for build artifacts
Resources:
  ArtifactBucket:
    Type: AWS::S3::Bucket
    Properties:
      VersioningConfiguration:
        Status: Enabled
      Tags:
        - Key: owner
          Value: web-team
Outputs:
  BucketName:
    Value: !Ref ArtifactBucket
```
== example Deploy and read the output
```bash
$ aws cloudformation deploy --template-file bucket.yaml --stack-name artifacts-dev

Waiting for changeset to be created..
Waiting for stack create/update to complete
Successfully created/updated stack - artifacts-dev
$ aws cloudformation describe-stacks --stack-name artifacts-dev --query 'Stacks[0].Outputs[0].OutputValue' --output text
artifacts-dev-artifactbucket-1a2b3c4d5e6f
```
== example Read the events
Events are listed newest first.
```bash
$ aws cloudformation describe-stack-events --stack-name artifacts-dev --query 'StackEvents[].[ResourceStatus,LogicalResourceId]' --output text
CREATE_COMPLETE	artifacts-dev
CREATE_COMPLETE	ArtifactBucket
CREATE_IN_PROGRESS	ArtifactBucket
CREATE_IN_PROGRESS	artifacts-dev
REVIEW_IN_PROGRESS	artifacts-dev
```
== fail "is in ROLLBACK_COMPLETE state and can not be updated"
cause: The first creation of this stack failed and was rolled back, leaving an empty stack record.
fix: Read the first failed event to find the reason, delete the stack, correct the template and create it again.
check: aws cloudformation describe-stacks --stack-name artifacts-dev --query 'Stacks[0].StackStatus' --output text
```output
ROLLBACK_COMPLETE
```
== fail "Template format error: Unresolved resource dependencies"
cause: A `!Ref` or `!GetAtt` names a logical ID that is not in the template, usually a typo.
fix: Match the reference to the declared logical ID. Run a linter before deploying.
check: cfn-lint bucket.yaml
```output
E1020 'ArtefactBucket' is not one of [...]
bucket.yaml:14:12
```
== fail Stack deletion fails on a bucket
cause: CloudFormation cannot delete an S3 bucket that still contains objects or object versions, so the stack goes to `DELETE_FAILED`.
fix: Empty the bucket, including old versions, and delete the stack again. If the data must survive, set `DeletionPolicy: Retain` before deleting.
check: aws s3api list-object-versions --bucket artifacts-dev-artifactbucket-1a2b3c4d5e6f --max-items 1 --query 'Versions[].Key'
```output
[
    "build-41.zip"
]
```
== practice
Deploy the template, then add a second tag and deploy again. Verify in the events that the bucket shows `UPDATE_COMPLETE` and its physical name did not change. Finally delete the stack and confirm with `describe-stacks` that AWS reports the stack does not exist.
== real
Teams keep one template per concern (network, database, service) and deploy the same file per environment with different parameters. The pleasant part is not managing state; the painful part is that updates are atomic per stack, so one failing resource rolls back unrelated changes in the same deployment. Smaller stacks limit that. Turn on termination protection for anything whose deletion would be an incident.
== takeaways
- A template is the description; a stack is the tracked result.
- AWS stores stack state, including physical resource IDs.
- Failed updates roll back; a failed first create leaves only deletion.
- Events are the primary debugging record.

> [!TIP] When a stack fails, scroll to the oldest failed event, not the newest. Later failures are usually cancellations caused by the first.
== quiz
? Where does CloudFormation keep the record of what a stack owns?
+ Inside the service, per stack
- In a state file next to your template
- In a DynamoDB table you must create
- In tags that you maintain by hand
= There is no state file for you to host.
? A new stack is in ROLLBACK_COMPLETE. What can you do with it?
+ Delete it and create it again
- Update it with a fixed template
- Resume creation where it stopped
- Rename it and keep its resources
= A failed initial create cannot be updated.
? Which is the only required template section?
+ Resources
- Parameters
- Outputs
- Mappings
= A template must declare at least one resource.
? Many events say "Resource creation cancelled". Which event matters?
+ The first failed one before the cancellations
- The last cancellation listed in the output
- The stack-level rollback completion event
- The initial in-progress event of the stack
= Others are consequences.
? A stack delete fails on a non-empty bucket. Why?
+ S3 refuses to delete buckets that still hold objects
- CloudFormation never deletes any S3 resources
- Buckets can only be deleted from the console
- Termination protection is applied to all buckets
= Empty it, or retain it by policy.

@@ cloudformation-iac-zero-hero-m02-parameters-and-mappings
summary: Make one template serve several environments and regions with typed parameters, mappings and conditions.
minutes: 35
== overview
Copying a template per environment guarantees that the copies diverge. Parameters let the deployer supply values; mappings hold lookup tables inside the template; conditions switch resources or properties on and off.

Together they give one reviewed file for dev and prod, with the differences visible in a short list.

Restraint matters. A template with thirty parameters is a program nobody can test, and deep conditional logic means the path used in prod may never have run in dev. If two environments differ in shape rather than size, separate templates that share nested parts are clearer.

The aim is that reading the parameter values for two environments tells a reviewer exactly how they differ, without comparing two long templates line by line.
== how
A parameter has a type, and optionally a default, allowed values or a pattern. AWS-specific types such as `AWS::EC2::VPC::Id` are checked against the account before any resource is made. A parameter of type `AWS::SSM::Parameter::Value<...>` takes the name of a Systems Manager parameter and resolves its current value at each create or update.

`Mappings` are two-level tables read with `!FindInMap`. Pseudo parameters such as `AWS::Region` and `AWS::AccountId` are supplied by the service. `Conditions` are evaluated once per operation and attached to resources or used in `!If`.

On update, a parameter you do not override keeps its previous value when you use `deploy`.

| Source of a value | Set by | Good for |
|---|---|---|
| Parameter | Person or pipeline | Choices per deployment |
| Mapping | Template author | Fixed tables per region or size |
| Pseudo parameter | AWS | Region, account, partition |
| SSM parameter type | Whoever maintains SSM | Current AMI IDs and shared values |

> [!GOTCHA] Changing a `Default` in the template does not change an existing stack's parameter. The stored value is reused until you pass a new one.
== diagram flow | How a property gets its value
Parameter :: environment chosen at deploy time
Condition :: decides whether this is production
Mapping :: size looked up for that environment
Property :: resource receives the final value
== walkthrough
An instance whose size comes from a mapping, whose AMI comes from a public SSM parameter and which gets an alarm only in prod.
== example Parameters, mapping and condition
```yaml
Parameters:
  Env:
    Type: String
    AllowedValues: [dev, prod]
    Default: dev
  AmiId:
    Type: AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>
    Default: /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64
Mappings:
  Sizes:
    dev:
      Type: t3.micro
    prod:
      Type: m6i.large
Conditions:
  IsProd: !Equals [!Ref Env, prod]
Resources:
  Web:
    Type: AWS::EC2::Instance
    Properties:
      ImageId: !Ref AmiId
      InstanceType: !FindInMap [Sizes, !Ref Env, Type]
  CpuAlarm:
    Type: AWS::CloudWatch::Alarm
    Condition: IsProd
    Properties:
      Namespace: AWS/EC2
      MetricName: CPUUtilization
      Dimensions:
        - Name: InstanceId
          Value: !Ref Web
      Statistic: Average
      Period: 300
      EvaluationPeriods: 3
      Threshold: 80
      ComparisonOperator: GreaterThanThreshold
```
== example Deploy production values
```bash
$ aws cloudformation deploy --template-file web.yaml --stack-name web-prod --parameter-overrides Env=prod

Waiting for changeset to be created..
Waiting for stack create/update to complete
Successfully created/updated stack - web-prod
$ aws cloudformation describe-stacks --stack-name web-prod --query 'Stacks[0].Parameters[].[ParameterKey,ParameterValue,ResolvedValue]' --output text
Env	prod	None
AmiId	/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64	ami-0123456789abcdef0
```
== fail A value outside AllowedValues is rejected
cause: The pipeline passed `Env=production` while the template accepts only `dev` and `prod`.
fix: Correct the value in the pipeline, or extend `AllowedValues` and add the matching mapping key together.
check: aws cloudformation deploy --template-file web.yaml --stack-name web-qa --parameter-overrides Env=production
```output
An error occurred (ValidationError) when calling the CreateChangeSet operation: Parameter 'Env' must be one of AllowedValues
```
== fail "Template error: Unable to get mapping for Sizes::qa::Type"
cause: `!FindInMap` asked for a key that the mapping does not contain, often after a new environment or region was added to parameters only.
fix: Add the key to the mapping. Keep `AllowedValues` and mapping keys in step.
check: grep -A6 "^Mappings:" web.yaml
```output
Mappings:
  Sizes:
    dev:
      Type: t3.micro
    prod:
      Type: m6i.large
```
== fail An instance is replaced during an update that only changed a tag
cause: The SSM-typed parameter resolved to a newer AMI at this update, and a changed `ImageId` requires replacement.
fix: Pin the AMI for stacks holding state (a plain `AWS::EC2::Image::Id` parameter), and always review a change set.
check: aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Version
```output
112
```
== practice
Add a `qa` environment with its own instance size and no alarm. Success means a change set for `Env=qa` lists only the instance, a change set for `Env=prod` lists the instance and the alarm, and an unknown value is refused before any change set exists.
== real
Teams store parameter values in files or pipeline variables per environment so a review can see what differs. Mappings full of AMI IDs per region rot quickly; SSM parameter types replaced most of them. The trade-off is that "latest" resolution makes updates less predictable, so many teams use it for disposable fleets behind Auto Scaling and pin it for single instances.
== takeaways
- Use typed parameters so bad input fails before provisioning.
- Stored parameter values outlive template default changes.
- Mappings are author-owned tables; parameters are deployer choices.
- SSM-typed parameters can move under you between updates.

> [!TIP] Use `Rules` in the template to reject invalid combinations, such as a small instance class with `Env` set to prod, before anything is created.
== quiz
? You change a parameter's default and redeploy an existing stack without overrides. Which value is used?
+ The one already stored with the stack
- The new default from the template
- An empty string until you set it
- The mapping entry with that name
= Defaults apply when no previous value exists.
? What is special about an `AWS::SSM::Parameter::Value<...>` parameter?
+ You pass a parameter name and the current value is resolved
- The value is encrypted and never shown in the stack
- It is resolved only once, when the template is written
- It allows values outside the account to be referenced
= Resolution happens at each operation.
? Which fails before any resource is created?
+ A parameter value not in AllowedValues
- A bucket that still contains objects
- An instance that fails its status checks
- A security group deleted outside the stack
= Parameter validation comes first.
? When are separate templates better than conditions?
+ The environments differ in structure, not only size
- The environments use different parameter values
- The environments are in two different regions
- The environments have different stack names
= Heavy branching creates untested paths.
? An alarm has `Condition: IsProd` and the stack is updated from prod to dev. What happens?
+ The alarm is removed from the stack
- The alarm stays but stops evaluating
- The update is rejected as invalid
- The alarm is retained outside the stack
= A false condition means the resource should not exist.

@@ cloudformation-iac-zero-hero-m03-resources-and-dependencies
summary: Control creation order, replacement and deletion behaviour so updates do not destroy data.
minutes: 40
== overview
Resources are not independent: a subnet needs a VPC, a service needs a role that already has its policy. CloudFormation builds a graph and creates things in a safe order, running unrelated branches in parallel.

Just as important is what happens to a resource when the template changes or the stack is deleted. Some property changes update in place; others create a new resource and remove the old one. For a database that difference is an outage and data loss.

You rarely need to order things by hand. Adding `DependsOn` everywhere slows deployments and hides the real relationships.

This module is about reading a template for those two things: what must exist before what, and what would be lost if a property changed. Both can be answered before anything is deployed.
== how
`!Ref` and `!GetAtt` create implicit dependencies. `DependsOn` adds one that no value expresses. Cycles are rejected.

Each property in the resource reference states its update behaviour: no interruption, some interruption, or replacement. On replacement CloudFormation creates the new resource first, repoints references, and deletes the old one in a cleanup phase.

`DeletionPolicy` applies when a resource leaves the stack or the stack is deleted. `UpdateReplacePolicy` applies to the old physical resource during a replacement. `CreationPolicy` makes CloudFormation wait for success signals from an instance or group.

| Policy value | Effect |
|---|---|
| `Delete` | Remove the physical resource (usual default) |
| `Retain` | Keep it, outside the stack |
| `Snapshot` | Take a snapshot first, for types that support it |
| `RetainExceptOnCreate` | Retain, but clean up if its creation rolls back |

> [!GOTCHA] `DeletionPolicy: Retain` alone does not protect against replacement. Without `UpdateReplacePolicy` the old database can still be deleted after a new empty one is created.
== diagram flow | A replacement during update
Create new :: a second physical resource is made
Repoint :: dependants are updated to the new ID
Commit :: update reaches its success point
Cleanup :: old resource is deleted or retained
== walkthrough
A database protected both ways, a function that must wait for a policy, and a listing that maps logical to physical IDs.
== example Protect data and order a role policy
```yaml
Resources:
  Db:
    Type: AWS::RDS::DBInstance
    DeletionPolicy: Snapshot
    UpdateReplacePolicy: Snapshot
    Properties:
      Engine: postgres
      DBInstanceClass: db.t4g.micro
      AllocatedStorage: "20"
      MasterUsername: app
      ManageMasterUserPassword: true

  FnRole:
    Type: AWS::IAM::Role
    Properties:
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal: {Service: lambda.amazonaws.com}
            Action: sts:AssumeRole

  FnQueuePolicy:
    Type: AWS::IAM::Policy
    Properties:
      PolicyName: read-queue
      Roles: [!Ref FnRole]
      PolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Action: [sqs:ReceiveMessage, sqs:DeleteMessage, sqs:GetQueueAttributes]
            Resource: !GetAtt Jobs.Arn

  Jobs:
    Type: AWS::SQS::Queue

  Worker:
    Type: AWS::Lambda::Function
    DependsOn: FnQueuePolicy
    Properties:
      Runtime: python3.13
      Handler: index.handler
      Role: !GetAtt FnRole.Arn
      Code:
        ZipFile: |
          def handler(event, context):
              return len(event["Records"])

  Mapping:
    Type: AWS::Lambda::EventSourceMapping
    Properties:
      EventSourceArn: !GetAtt Jobs.Arn
      FunctionName: !Ref Worker
```
== example Map logical IDs to real resources
```bash
$ aws cloudformation list-stack-resources --stack-name worker --query 'StackResourceSummaries[].[LogicalResourceId,PhysicalResourceId,ResourceStatus]' --output text
Db	worker-db-1abc2def3ghi	CREATE_COMPLETE
FnRole	worker-FnRole-4jkl5mno	CREATE_COMPLETE
Jobs	https://sqs.us-east-1.amazonaws.com/111122223333/worker-Jobs-6pqr	CREATE_COMPLETE
Worker	worker-Worker-7stu8vwx	CREATE_COMPLETE
...
```
== fail "Circular dependency between resources"
cause: Two resources reference each other, classically two security groups with inline rules pointing at one another.
fix: Move one or both rules into separate `AWS::EC2::SecurityGroupIngress` resources so the groups can be created first.
check: cfn-lint sg.yaml
```output
E3004 Circular Dependencies for resource AppSg. Circular dependency with [DbSg]
```
== fail "cannot update a stack when a custom-named resource requires replacing"
cause: A change needs replacement, but the resource has a fixed physical name, so a new one cannot be created beside the old.
fix: Change the name in the same update, or remove the fixed name and let CloudFormation generate it.
check: aws cloudformation describe-stack-events --stack-name worker --query "StackEvents[?ResourceStatus=='UPDATE_FAILED'].ResourceStatusReason" --output text
```output
CloudFormation cannot update a stack when a custom-named resource requires replacing. Rename worker-db and update the stack again.
```
== fail Event source mapping fails because the role lacks SQS permissions
cause: The mapping was created before the permissions policy was attached, or the policy is missing an action.
fix: Make the function or the mapping depend on the policy resource and check the three SQS actions.
check: aws iam list-role-policies --role-name worker-FnRole-4jkl5mno
```output
{
    "PolicyNames": []
}
```
== practice
Add `DependsOn` and both policies to a stack with an SQS queue and set `DeletionPolicy: Retain` on the queue. Delete the stack. The task passes when the queue still answers `aws sqs get-queue-url` while the other resources are gone. Then delete the queue yourself.
== real
Reviewers look at the change set's replacement column for stateful resources before anything else. Teams put databases and buckets in a separate stack that changes rarely, with termination protection, so daily application deployments cannot replace them. Retained resources are the other side: they accumulate as orphans that still cost money, so record them and reimport or delete them.
== takeaways
- References order resources; `DependsOn` is for hidden needs only.
- Check "update requires" in the resource reference before changing a property.
- Set both deletion and update-replace policies on data.
- Fixed physical names block replacement.

> [!TIP] Run `aws cloudformation deploy --no-execute-changeset` for any change to a stateful resource and read it before executing.
== quiz
? What creates an implicit dependency?
+ Using `!Ref` or `!GetAtt` on another resource
- Declaring one resource above another
- Giving two resources the same tag key
- Using similar logical ID prefixes
= Order in the file is irrelevant.
? Which setting protects the old database when an update replaces it?
+ UpdateReplacePolicy
- DeletionPolicy
- CreationPolicy
- DependsOn
= DeletionPolicy does not cover the replaced instance by itself.
? Two security groups reference each other inline. Fix?
+ Put a rule in a separate ingress resource
- Add DependsOn from each to the other
- Deploy the same stack two times in a row
- Give both groups the same fixed name
= It breaks the cycle.
? Why can a fixed `DBInstanceIdentifier` block an update?
+ The replacement needs that name while the old one holds it
- RDS never allows any modification of a named instance
- CloudFormation forbids physical names on all resources
- Named resources are excluded from change sets
= Create-before-delete needs a free name.
? A Lambda fails on first invocation setup for lack of permissions although the policy is in the template. Why possible?
+ Nothing made the function or mapping wait for the policy
- IAM policies are only applied after the stack completes
- Lambda ignores policies defined by CloudFormation
- The queue was created in a different availability zone
= The role ARN reference does not include the separate policy.

@@ cloudformation-iac-zero-hero-m04-nested-stacks-and-modules
summary: Split large templates with nested stacks, cross-stack exports and registry modules, and know which to use.
minutes: 45
== overview
A template that grows to hundreds of resources is slow to review and risky to change. CloudFormation offers several ways to divide and reuse.

Nested stacks are child stacks declared as resources of a parent; they deploy together. Cross-stack references let independent stacks share values. Modules package a fragment of resources as a new type in the CloudFormation registry.

The right choice follows lifecycle. Things that change together can be nested. Things owned by different teams, or that must survive each other, belong in separate stacks. Nesting everything under one root recreates the monolith with extra indirection.

Reuse has a second benefit: a reviewed network or database definition is used again instead of being retyped with small mistakes. The cost is that every split adds an interface you must keep stable.
== how
A nested stack is an `AWS::CloudFormation::Stack` resource whose `TemplateURL` points to S3. The parent passes `Parameters` and reads child `Outputs` with `!GetAtt Child.Outputs.Name`. `aws cloudformation package` uploads local child templates and rewrites the URLs.

Exports are region-wide names unique per account. `Fn::ImportValue` reads one, and CloudFormation then refuses to change or remove that export while any stack imports it.

A module is registered as a type ending in `::MODULE`. It expands into its resources during deployment, and their logical IDs are prefixed with the module's logical ID. `Fn::ForEach`, enabled by the `AWS::LanguageExtensions` transform, repeats resources within one template.

| Mechanism | Deployed | Coupling | Use for |
|---|---|---|---|
| Nested stack | With parent | Parent owns child | One application split up |
| Export and import | Separately | Export is locked while used | Shared network values |
| SSM parameter lookup | Separately | Loose | Values that may change |
| Module | Inside the stack | Versioned type | Standard building blocks |

> [!GOTCHA] Change a child stack only through its parent. Updating it directly makes the parent's record wrong and the next parent update can undo or fail on your change.
== diagram map | A root stack and its parts | Root stack
Network child :: VPC and subnets, exposes IDs
Data child :: database, takes subnet IDs
Service child :: compute, takes database endpoint
S3 bucket :: holds the packaged child templates
== walkthrough
A parent that wires two children together, the packaging step, and a shared export.
== example Parent passing one child's output to another
```yaml
Resources:
  Network:
    Type: AWS::CloudFormation::Stack
    Properties:
      TemplateURL: ./network.yaml
  Data:
    Type: AWS::CloudFormation::Stack
    Properties:
      TemplateURL: ./data.yaml
      Parameters:
        SubnetIds: !GetAtt Network.Outputs.PrivateSubnetIds
```
== example Package and deploy
```bash
$ aws cloudformation package --template-file root.yaml --s3-bucket acme-cfn-artifacts --output-template-file packaged.yaml
Uploading to 9f8e7d6c5b4a3210.template  1422 / 1422.0  (100.00%)
Successfully packaged artifacts and wrote output template to file packaged.yaml.
...
$ aws cloudformation deploy --template-file packaged.yaml --stack-name shop
Waiting for changeset to be created..
Waiting for stack create/update to complete
Successfully created/updated stack - shop
```
== example Export from one stack, see who imports it
The network stack declares an output with `Export: {Name: net-vpc-id}` and others use `!ImportValue net-vpc-id`.
```bash
$ aws cloudformation list-imports --export-name net-vpc-id
{
    "Imports": [
        "shop-api",
        "shop-worker"
    ]
}
```
== fail "Embedded stack ... was not successfully created"
cause: A resource inside the child failed. The parent event only names the child.
fix: Open the child stack's events and read its first failure. Use `--disable-rollback` in a test environment to keep the failed child for inspection.
check: aws cloudformation list-stacks --stack-status-filter CREATE_FAILED ROLLBACK_COMPLETE DELETE_COMPLETE --query 'StackSummaries[?ParentId!=`null`].[StackName,StackStatus]' --output text
```output
shop-Data-1ABCDEF2GHIJ	DELETE_COMPLETE
```
== fail "Cannot delete export net-vpc-id as it is in use by shop-api"
cause: An update or delete would remove or change an export that another stack imports.
fix: Move importers to a new export or a parameter first, then change the producer.
check: aws cloudformation list-imports --export-name net-vpc-id --query Imports --output text
```output
shop-api	shop-worker
```
== fail "S3 error: Access Denied" on a nested template
cause: The deploying identity or service role cannot read the object in `TemplateURL`, or the URL points to a deleted or wrong-region object.
fix: Grant `s3:GetObject` on the artifact bucket and repackage rather than editing URLs by hand.
check: aws s3api head-object --bucket acme-cfn-artifacts --key 9f8e7d6c5b4a3210.template
```output
An error occurred (403) when calling the HeadObject operation: Forbidden
```
== practice
Split a template with a VPC and a security group into a root and two children, passing the VPC ID through outputs and parameters. You succeed when one `deploy` of the packaged root creates three stacks, and changing only a security group rule produces an update in that child while the network child's last update time does not change.
== real
Common practice is a few independent stacks per system linked by SSM parameters or a small number of exports, with nesting used inside one team's application. Exports look tidy until a producer needs replacement and twenty importers block it. Modules suit organisation standards but need version management in every account and region, so many teams use CDK or shared templates instead.
== takeaways
- Divide by lifecycle and ownership first, size second.
- Debug nested failures in the child's events.
- An imported export cannot change.
- Update nested stacks from the root only.

> [!TIP] Create change sets for a root stack with `--include-nested-stacks` to see what will happen inside the children before executing.
== quiz
? How does a parent read a value from a nested stack?
+ `!GetAtt Child.Outputs.Name`
- `!ImportValue` on the child's logical ID
- `!Ref` on an output name of the child
- `!FindInMap` on the child's template
= Child outputs are attributes of the stack resource.
? Why does removing an export fail?
+ Another stack still imports it
- Exports are permanent once created
- Only the root account may remove one
- The stack must first be nested
= Remove importers first.
? A nested stack update is made directly on the child. What is the risk?
+ The parent is unaware and may conflict at its next update
- AWS immediately deletes the child from the account
- The parent's template is rewritten to match the child
- The change is blocked in every case by the service
= The parent owns the child's configuration.
? Parent events only say the embedded stack failed. Where is the reason?
+ In the child stack's events
- In the parent's parameters
- In the S3 bucket access logs
- In the export list of the region
= The resource-level error is recorded in the child.
? What does `aws cloudformation package` do with a local `TemplateURL`?
+ Uploads the file to S3 and rewrites the reference
- Merges the child resources into the parent template
- Validates the child and then removes the property
- Registers the child as a module in the registry
= The service needs templates in S3.

@@ cloudformation-iac-zero-hero-m05-change-sets-and-drift
summary: Preview what an update will replace and find resources changed outside the stack before they surprise you.
minutes: 45
== overview
Two questions come before any risky deployment: what will this update do, and does the stack still look the way CloudFormation thinks it does?

A change set answers the first: a computed list of additions, modifications, removals and replacements that you review and then execute. Drift detection answers the second: it compares live resource properties with the stack's template.

Neither is a full simulation. A change set cannot promise that every API call will succeed, and drift detection covers only supported resource types and properties you set explicitly. Both reduce surprises; neither removes the need to test in a non-production stack.

Used together they let you approve a deployment knowing what will happen to each resource and which manual changes are already sitting in the environment.
== how
`create-change-set` compares the new template and parameters with the stack's current ones. Each resource change has an `Action` (Add, Modify, Remove, among others) and for modifications a `Replacement` of True, False or Conditional. Executing applies exactly that change set; if the stack changes first, it is invalidated.

A standard change set does not look at live configuration. Drift detection does: it reads each supported resource and reports MODIFIED or DELETED with property differences. Drift-aware change sets (`--deployment-mode REVERT_DRIFT`) compare three things, actual, previous and new, and bring drifted resources back to the template.

| Tool | Compares | Changes anything |
|---|---|---|
| Change set | New template vs previous | Only when executed |
| Drift detection | Live vs previous template | No |
| Drift-aware change set | Actual, previous and new | Only when executed |

> [!GOTCHA] Drift detection does not check properties you never declared. A rule added to a resource's undeclared list, or a setting left at its default, can change without being reported.
== diagram flow | A reviewed update
Detect drift :: see manual changes first
Create change set :: compute the plan
Review :: look for replacement and removal
Execute :: apply that exact plan
Verify :: events and application checks
== walkthrough
Create and read a change set, then detect a manual change to a security group.
== example Review before executing
```bash
$ aws cloudformation create-change-set --stack-name web-prod --change-set-name resize --template-body file://web.yaml --parameters ParameterKey=Env,ParameterValue=prod ParameterKey=AmiId,UsePreviousValue=true
{
    "Id": "arn:aws:cloudformation:us-east-1:111122223333:changeSet/resize/1a2b3c",
    "StackId": "arn:aws:cloudformation:us-east-1:111122223333:stack/web-prod/4d5e6f"
}
$ aws cloudformation describe-change-set --stack-name web-prod --change-set-name resize --query 'Changes[].ResourceChange.[Action,LogicalResourceId,Replacement]' --output text
Modify	Web	Conditional
```
== example Run drift detection
```bash
$ aws cloudformation detect-stack-drift --stack-name web-prod
{
    "StackDriftDetectionId": "b78ac9b0-dec1-11e7-a451-503a3example"
}
$ aws cloudformation describe-stack-resource-drifts --stack-name web-prod --stack-resource-drift-status-filters MODIFIED --query 'StackResourceDrifts[].PropertyDifferences'
[
    [
        {
            "PropertyPath": "/SecurityGroupIngress/1",
            "ExpectedValue": "null",
            "ActualValue": "{\"CidrIp\":\"198.51.100.7/32\",\"FromPort\":22,\"IpProtocol\":\"tcp\",\"ToPort\":22}",
            "DifferenceType": "ADD"
        }
    ]
]
```
== example Preview reverting that drift
```bash
$ aws cloudformation create-change-set --stack-name web-prod --change-set-name revert --use-previous-template --parameters ParameterKey=Env,UsePreviousValue=true ParameterKey=AmiId,UsePreviousValue=true --deployment-mode REVERT_DRIFT
{
    "Id": "arn:aws:cloudformation:us-east-1:111122223333:changeSet/revert/7g8h9i",
    "StackId": "arn:aws:cloudformation:us-east-1:111122223333:stack/web-prod/4d5e6f"
}
```
== fail "The submitted information didn't contain changes"
cause: Template and parameter values match the current stack, so the change set ends in `FAILED` status. Manual drift does not count for a standard change set.
fix: Delete the empty change set. To remove drift, use a drift-aware change set.
check: aws cloudformation describe-change-set --stack-name web-prod --change-set-name resize --query '[Status,StatusReason]' --output text
```output
FAILED	The submitted information didn't contain changes. Submit different information to create a change set.
```
== fail "Replacement: True" appears for a database
cause: A property that requires replacement was changed, such as the engine's storage encryption setting or a fixed identifier.
fix: Do not execute. Revert the property, or plan a migration with snapshot and restore.
check: aws cloudformation describe-change-set --stack-name data-prod --change-set-name upd --query "Changes[?ResourceChange.Replacement=='True'].ResourceChange.LogicalResourceId" --output text
```output
Db
```
== fail Change set cannot be executed any more
cause: The stack was updated after the change set was created, which makes earlier change sets obsolete.
fix: Create a fresh change set from the current state and review it again.
check: aws cloudformation list-change-sets --stack-name web-prod --query 'Summaries[].[ChangeSetName,ExecutionStatus]' --output text
```output
resize	OBSOLETE
```
== practice
Add a tag to a resource through its service console or CLI, run drift detection, then create both a standard and a drift-aware change set with the unchanged template. Record which one shows work to do. Finish when drift detection reports `IN_SYNC`, either by updating the template to match or by reverting.
== real
Pipelines create the change set, attach it to the pull request or approval, and execute that exact one after approval. Drift checks run on a schedule, or through an AWS Config managed rule, because waiting for the next release to discover a hand edit is too late. During incidents manual changes are normal; the discipline is writing them back into the template afterwards.
== takeaways
- Read Action and Replacement before executing anything stateful.
- A standard change set compares templates, not live resources.
- Drift detection covers declared, supported properties only.
- An intervening update invalidates older change sets.

> [!TIP] Name change sets after the commit SHA. During an incident you can match a stack event to the exact code that was approved.
== quiz
? A resource was edited by hand. A standard change set with the same template shows what?
+ No changes, because it compares templates
- A modification that reverts the manual edit
- A replacement of the edited resource
- An error that the stack has drifted
= It does not read live configuration.
? What does Replacement "True" mean?
+ A new physical resource will take the old one's place
- The property is updated with a short restart
- The change applies only to stack tags
- The old template is replaced but not the resource
= Data on the old resource does not move by itself.
? Which finding can drift detection miss?
+ A change to a property the template never set
- A declared ingress rule that was removed
- A resource deleted outside the stack
- A declared tag value changed by hand
= Only explicit properties are compared.
? What does `--deployment-mode REVERT_DRIFT` add?
+ A comparison with actual state to restore drifted resources
- Automatic execution of the change set once it is created
- Deletion of every resource that was created by hand
- A rollback of the stack to its first template version
= It is a three-way comparison.
? Why execute the reviewed change set rather than redeploying?
+ You apply exactly what was approved
- Change sets run faster than any update
- Redeploying is blocked after a review
- Change sets skip all permission checks
= A new computation could differ.

@@ cloudformation-iac-zero-hero-m06-stacksets-multi-account
summary: Deploy one template to many accounts and regions with StackSets and control how failures spread.
minutes: 45
== overview
Some resources must exist in every account: an audit role, a logging configuration, a budget alarm, an AWS Config recorder. Deploying them by hand or with a loop of CLI calls misses new accounts and leaves no overview.

A StackSet holds one template and creates a stack instance in each target account and region. With AWS Organizations it can deploy automatically to accounts as they join an organisational unit.

It is meant for uniform baselines. Application stacks that differ per team, or need ordered dependencies between accounts, are better handled by pipelines. A mistake in a StackSet template reaches everything it targets.

It also gives one place to see which accounts have the current baseline and which failed, which a script looping over accounts cannot show after it exits.
== how
The StackSet lives in an administrator account. There are two permission models. Self-managed uses roles you create: an administration role in the administrator account that assumes an execution role in each target. Service-managed uses trusted access with Organizations; AWS creates the roles, targets are organisational units, and auto-deployment is available. Service-managed StackSets do not deploy stack instances into the management account.

Operations are asynchronous. Preferences set how many accounts run at once (`MaxConcurrentCount` or `MaxConcurrentPercentage`), how many failures are tolerated per region (`FailureToleranceCount` or `FailureTolerancePercentage`) and whether regions run one after another or in parallel. An instance is CURRENT, OUTDATED or INOPERABLE.

| | Self-managed | Service-managed |
|---|---|---|
| Roles | You create them | Created by AWS |
| Targets | Account IDs | Organisational units |
| New accounts | Add by hand | Auto-deployment |
| Needs Organizations | No | Yes |

> [!GOTCHA] Named IAM roles are global within an account. Deploying a template with a fixed `RoleName` to several regions makes every region after the first fail with "already exists".
== diagram flow | One StackSet operation
StackSet :: template held in the admin account
Targets :: organisational units and regions chosen
Rollout :: a few accounts at a time
Tolerance check :: stop when failures exceed the limit
Instances :: one stack per account and region
== walkthrough
Create a service-managed StackSet, roll it out cautiously and inspect what failed.
== example Create the StackSet
```bash
$ aws cloudformation create-stack-set --stack-set-name baseline-audit --template-body file://audit.yaml --permission-model SERVICE_MANAGED --auto-deployment Enabled=true,RetainStacksOnAccountRemoval=false --capabilities CAPABILITY_NAMED_IAM
{
    "StackSetId": "baseline-audit:1a2b3c4d-1111-2222-3333-444455556666"
}
```
== example Roll out to an OU with a tight failure limit
```bash
$ aws cloudformation create-stack-instances --stack-set-name baseline-audit --deployment-targets OrganizationalUnitIds=ou-ab12-11111111 --regions us-east-1 --operation-preferences MaxConcurrentCount=2,FailureToleranceCount=0
{
    "OperationId": "9c8b7a6d-aaaa-bbbb-cccc-ddddeeeeffff"
}
```
== example See each account's result
```bash
$ aws cloudformation list-stack-set-operation-results --stack-set-name baseline-audit --operation-id 9c8b7a6d-aaaa-bbbb-cccc-ddddeeeeffff --query 'Summaries[].[Account,Region,Status,StatusReason]' --output text
222233334444	us-east-1	SUCCEEDED	None
333344445555	us-east-1	FAILED	ResourceLogicalId:AuditRole, ... already exists ...
444455556666	us-east-1	CANCELLED	Cancelled since failure tolerance has exceeded
```
== fail "should have 'AWSCloudFormationStackSetExecutionRole' role with trust relationship"
cause: In the self-managed model the execution role is missing in the target account or does not trust the administration role.
fix: Create the execution role in that account with a trust policy naming the administrator role, then retry the operation.
check: aws iam get-role --role-name AWSCloudFormationStackSetExecutionRole --query Role.AssumeRolePolicyDocument
```output
An error occurred (NoSuchEntity) when calling the GetRole operation: The role with name AWSCloudFormationStackSetExecutionRole cannot be found.
```
== fail Service-managed StackSet creation is refused
cause: Trusted access between CloudFormation StackSets and Organizations is not activated, or a delegated administrator omitted `--call-as DELEGATED_ADMIN`.
fix: Activate access from the management account with `aws cloudformation activate-organizations-access`, and pass the call-as option from a delegated account.
check: aws cloudformation describe-organizations-access
```output
{
    "Status": "DISABLED"
}
```
== fail Instances stay OUTDATED after an update
cause: The update operation stopped on exceeded tolerance, so the remaining accounts kept the previous template.
fix: Fix the failing accounts, then run `update-stack-set` again.
check: aws cloudformation list-stack-instances --stack-set-name baseline-audit --query "Summaries[?Status!='CURRENT'].[Account,Region,Status]" --output text
```output
333344445555	us-east-1	OUTDATED
444455556666	us-east-1	OUTDATED
```
== practice
In a test organisation, deploy a StackSet creating a parameter in SSM to an OU with two accounts. Then update it with a template that fails in one account (for example a parameter name already created by hand there) with tolerance zero. You are done when you can name the failed account from the operation results and, after removing the conflict, every instance reports `CURRENT`.
== real
Organisations roll out in rings: a sandbox OU first, then non-production, then production, with tolerance zero and low concurrency at the start. Common pain is accounts that are suspended, restricted by a service control policy, or already holding a same-named resource from earlier manual setup. A delegated administrator account keeps daily StackSet work out of the management account.
== takeaways
- One template, many stack instances, each with its own result.
- Concurrency and tolerance decide how far a bad change travels.
- Service-managed adds auto-deployment for new accounts.
- Global names collide across regions.

> [!TIP] Deploy IAM resources in one region only and regional resources in a second StackSet that targets all regions.
== quiz
? What is a stack instance?
+ The stack for one account and region under a StackSet
- A running copy of an EC2 instance built by a stack
- A version of the StackSet template kept in S3
- An IAM session used by the administrator account
= Each target pair gets one.
? Which model can deploy automatically to new accounts in an OU?
+ Service-managed
- Self-managed
- Nested stacks
- Change sets
= Auto-deployment needs Organizations integration.
? What does a failure tolerance of zero do?
+ Stops a region's rollout after the first failure
- Retries each failed account until it succeeds
- Ignores failures and continues with all accounts
- Prevents any deployment until all are validated
= It limits the spread of a bad change.
? A template with a fixed RoleName fails in the second region. Why?
+ IAM role names are unique per account, not per region
- StackSets may only be deployed to one single region
- IAM resources are not permitted in any StackSet
- The second region lacks an S3 bucket for templates
= IAM is global.
? Which account do service-managed StackSets skip?
+ The organisation's management account
- The newest member account in the OU
- Any account using more than one region
- The accounts with a delegated administrator
= Deploy there separately if needed.

@@ cloudformation-iac-zero-hero-m07-iam-and-security
summary: Limit what a deployment can do with service roles, stack policies, secret references and pre-deployment rules.
minutes: 45
== overview
Whoever can deploy a template can create whatever the deploying identity is allowed to create, including new IAM roles with more power. CloudFormation security is about that identity, about protecting live resources from bad updates, and about keeping secrets out of templates.

The controls are service roles, capability acknowledgements, stack policies, termination protection, dynamic references for secrets and policy checks on templates.

None replaces account boundaries. A service role with administrator access handed to every developer is administrator access with an extra step.

Think of it as three questions: what can this deployment do, what can it not be allowed to damage, and where do its passwords live. Each has its own control, and leaving one unanswered leaves a gap the others do not cover.
== how
Without a role, CloudFormation calls AWS with the caller's permissions. With `--role-arn` it assumes that service role instead; the caller then needs only CloudFormation actions plus `iam:PassRole` for it. The stack keeps using the role for later operations, so anyone able to update the stack acts with its power.

Templates that create IAM resources require `CAPABILITY_IAM` or `CAPABILITY_NAMED_IAM`, an acknowledgement rather than a permission.

A stack policy restricts which resources updates may modify, replace or delete. `{{resolve:secretsmanager:...}}` and `{{resolve:ssm-secure:...}}` fetch secrets at deploy time. `NoEcho` only masks a parameter in API output. CloudFormation Hooks can block operations that break rules, and `cfn-guard` checks templates earlier.

| Control | Protects against |
|---|---|
| Service role with narrow policy | Deployments exceeding their scope |
| Stack policy | Accidental replace or delete in updates |
| Termination protection | Accidental stack deletion |
| Guard rules and Hooks | Non-compliant resources |

> [!GOTCHA] A `NoEcho` parameter copied into an output, metadata or a resource property that the service displays is no longer hidden. Prefer dynamic references to secrets passed as parameters.
== diagram layers | Checks between a commit and a resource
Template rules :: guard checks in review
Caller permissions :: may start the operation and pass the role
Service role :: limits which AWS calls are made
Stack policy :: protects named resources during updates
Organisation policy :: outer limit for the account
== walkthrough
A stack policy that protects the database, a secret used by reference, and a guard rule run locally.
== example Protect a resource from replacement
```bash
$ cat policy.json
{
  "Statement": [
    {"Effect": "Allow", "Action": "Update:*", "Principal": "*", "Resource": "*"},
    {"Effect": "Deny", "Action": ["Update:Replace", "Update:Delete"], "Principal": "*",
     "Resource": "LogicalResourceId/Db"}
  ]
}
$ aws cloudformation set-stack-policy --stack-name data-prod --stack-policy-body file://policy.json
$ aws cloudformation update-termination-protection --enable-termination-protection --stack-name data-prod
{
    "StackId": "arn:aws:cloudformation:us-east-1:111122223333:stack/data-prod/4d5e6f"
}
```
== example Use a secret without putting it in the template
```yaml
Resources:
  Db:
    Type: AWS::RDS::DBInstance
    Properties:
      Engine: postgres
      DBInstanceClass: db.t4g.micro
      AllocatedStorage: "20"
      MasterUsername: app
      MasterUserPassword: "{{resolve:secretsmanager:prod/db:SecretString:password}}"
```
== example Check a template with a guard rule
```bash
$ cat rules.guard
let buckets = Resources.*[ Type == 'AWS::S3::Bucket' ]

rule bucket_blocks_public when %buckets !empty {
  %buckets.Properties.PublicAccessBlockConfiguration exists
}
$ cfn-guard validate --data bucket.yaml --rules rules.guard
bucket.yaml Status = FAIL
FAILED rules
rules.guard/bucket_blocks_public    FAIL
...
```
== fail "Requires capabilities : [CAPABILITY_NAMED_IAM]"
cause: The template creates IAM resources with custom names and the request did not acknowledge it.
fix: Review the IAM resources, then add `--capabilities CAPABILITY_NAMED_IAM`.
check: grep -nE "RoleName|UserName|GroupName|ManagedPolicyName" template.yaml
```output
14:      RoleName: app-deployer
```
== fail "is not authorized to perform: iam:PassRole"
cause: The caller tried to use a service role but may not pass it to CloudFormation.
fix: Allow `iam:PassRole` on that specific role ARN, with the condition `iam:PassedToService` set to `cloudformation.amazonaws.com`.
check: aws sts get-caller-identity --query Arn --output text
```output
arn:aws:sts::111122223333:assumed-role/developer/ana
```
== fail "Action denied by stack policy"
cause: The update would replace or delete a resource that the stack policy protects. This is the policy working.
fix: Confirm the change is intended and data is safe, then run that one update with a temporary override using `--stack-policy-during-update-body`.
check: aws cloudformation get-stack-policy --stack-name data-prod --query StackPolicyBody --output text
```output
{"Statement":[{"Effect":"Allow",...},{"Effect":"Deny",...,"Resource":"LogicalResourceId/Db"}]}
```
== practice
Create a service role that may manage only SQS, deploy a queue with it, then try adding an SNS topic to the same stack. It passes when the queue deploys, the topic update fails with an authorisation error naming SNS, and the stack returns to its previous good state.
== real
Platform teams give pipelines a service role per environment, limited by permissions boundaries so that roles created by templates cannot exceed them. Deleting a service role before its stacks leaves those stacks unable to update or delete until it is recreated. Audit who can call `UpdateStack` on stacks with powerful roles: it is privilege through the back door.
== takeaways
- The stack acts with its service role for everyone who can update it.
- Capabilities acknowledge IAM creation; they grant nothing.
- Stack policy and termination protection guard different events.
- Reference secrets dynamically instead of passing them around.

> [!TIP] Condition developer policies on `cloudformation:RoleArn` so stacks can only be created with an approved service role.
== quiz
? A developer may update a stack that has an administrator service role. What can they effectively do?
+ Anything the role allows, through template changes
- Only actions in their own IAM policy
- Only read operations on the stack
- Nothing until they also own the role
= The role is used for the stack's operations.
? What does CAPABILITY_IAM grant?
+ No permission; it acknowledges IAM resources
- Permission to create any IAM role
- Permission to pass roles to services
- Administrator access for this deployment
= It is a confirmation step.
? Which stops an accidental `delete-stack`?
+ Termination protection
- A stack policy
- A NoEcho parameter
- A change set
= Stack policies apply to updates.
? Where does the value of a secretsmanager dynamic reference live?
+ In Secrets Manager, resolved at deploy time
- In the template file, encrypted by CloudFormation
- In the stack parameters as NoEcho text
- In the stack outputs for later retrieval
= The template holds only the reference.
? An update is denied by stack policy. Best response?
+ Verify the replacement is intended before overriding once
- Remove the stack policy permanently from the stack
- Delete the stack and recreate it from the template
- Retry until the service accepts the same update
= The denial is a prompt to check the data impact.

@@ cloudformation-iac-zero-hero-m08-ci-cd-integration
summary: Lint, review change sets and deploy stacks from a pipeline with short-lived credentials.
minutes: 40
== overview
Deploying from a laptop means unreviewed templates and long-lived credentials. A pipeline checks every change, shows reviewers the change set and applies the merged version with a dedicated role.

The order of checks matters: cheap static analysis first, then policy rules, then a change set against the real stack, then execution behind an approval for production.

Automation should not execute replacements of stateful resources without a person looking. If your team cannot say what happens on a failed deployment at night, automate the checks first and the execution later.

The same pipeline also leaves a record of who approved which change and when it ran, which answers most questions after an incident. It should be boring: identical steps for every stack and environment.
== how
The job obtains AWS credentials through OIDC and uses `aws cloudformation package` for local artifacts. `deploy` creates a change set and executes it; with `--no-execute-changeset` it stops after creating it. `--no-fail-on-empty-changeset` keeps a no-op from failing the job. A service role passed with `--role-arn` separates the pipeline's permissions from the resources'.

A stack accepts one operation at a time, so jobs for the same stack must be serialised.

Git sync is the service-side alternative: CloudFormation watches a repository and applies a deployment file listing the template path, parameters and tags.

| Stage | Tool | Needs AWS |
|---|---|---|
| Lint | `cfn-lint` | No |
| Policy | `cfn-guard` | No |
| Plan | `deploy --no-execute-changeset` | Yes |
| Apply | `execute-change-set` or `deploy` | Yes |

> [!GOTCHA] `aws cloudformation validate-template` checks little more than syntax. It does not tell you that a property name is wrong or a value is invalid; use `cfn-lint` for that.
== diagram flow | Pipeline for one stack
Lint :: template and guard rules
Package :: artifacts uploaded to S3
Change set :: plan against the live stack
Approve :: person reads replacements
Execute :: apply and wait for completion
== walkthrough
A workflow that lints and plans on pull requests and deploys on main, then the failure you see when a deployment does not succeed.
== example GitHub Actions workflow
```yaml
name: cfn
on:
  pull_request:
  push:
    branches: [main]
permissions:
  id-token: write
  contents: read
concurrency:
  group: cfn-web-prod
  cancel-in-progress: false
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install cfn-lint
      - run: cfn-lint template.yaml
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_ROLE_ARN }}
          aws-region: us-east-1
      - name: Plan or deploy
        run: |
          EXTRA=""
          if [ "${{ github.event_name }}" = "pull_request" ]; then EXTRA="--no-execute-changeset"; fi
          aws cloudformation deploy --template-file template.yaml --stack-name web-prod \
            --role-arn "${{ vars.CFN_ROLE_ARN }}" --no-fail-on-empty-changeset $EXTRA
```
== example Plan output to review
```bash
$ aws cloudformation deploy --template-file template.yaml --stack-name web-prod --no-execute-changeset

Waiting for changeset to be created..
Changeset created successfully. Run the following command to review changes:
aws cloudformation describe-change-set --change-set-name arn:aws:cloudformation:us-east-1:111122223333:changeSet/awscli-cloudformation-package-deploy-1798545600/1a2b
```
== example A Git sync deployment file
```yaml
template-file-path: ./template.yaml
parameters:
  Env: prod
tags:
  owner: web-team
```
== fail "Failed to create/update the stack" with little detail
cause: The `deploy` command reports only that the operation failed; the reason is in the stack events.
fix: Add a step that runs on failure and prints failed events into the job log.
check: aws cloudformation describe-stack-events --stack-name web-prod --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" --output text
```output
Web	Resource handler returned message: "... InsufficientInstanceCapacity ..."
```
== fail "is in UPDATE_IN_PROGRESS state and can not be updated"
cause: Two runs target the same stack, or an earlier job was cancelled while the operation continued in AWS.
fix: Serialise jobs per stack and wait for completion before retrying. Cancelling the CI job does not cancel the stack operation.
check: aws cloudformation describe-stacks --stack-name web-prod --query 'Stacks[0].StackStatus' --output text
```output
UPDATE_IN_PROGRESS
```
== fail "Templates with a size greater than 51,200 bytes must be deployed via an S3 Bucket"
cause: The template outgrew the direct request limit.
fix: Add `--s3-bucket` to `deploy`, and consider splitting the template.
check: wc -c template.yaml
```output
   61240 template.yaml
```
== practice
Set up the workflow against a sandbox stack. A pull request that renames a queue's `QueueName` must produce a change set showing replacement and leave the queue untouched. After merging, the job must finish green and `describe-stacks` must show `UPDATE_COMPLETE`. A second run with no changes must also be green.
== real
Teams delete stale change sets, restrict the pull request role to creating and reading them, and give execution rights only to the main-branch role. Long operations such as databases or distributions can outlast job timeouts, so the pipeline must be safe to rerun and check status first. Git sync removes pipeline code but offers fewer custom gates.
== takeaways
- Lint and guard before anything touches AWS.
- Review a change set, then execute with a different, stronger role.
- The stack operation continues even if the job dies.
- Print failed events automatically.

> [!TIP] Give the pull request role permission to create and describe change sets but not execute them; the separation is then enforced by IAM, not by the workflow file.
== quiz
? What does `--no-execute-changeset` do?
+ Creates the change set and stops before applying it
- Applies the change without creating a change set
- Validates the template syntax without calling AWS
- Deletes change sets that were not yet executed
= It is the plan stage.
? Which tool finds a misspelled resource property before deployment?
+ cfn-lint
- validate-template
- list-stacks
- package
= cfn-lint checks resource schemas.
? The CI job is cancelled during an update. What happens in AWS?
+ The stack operation carries on
- The stack rolls back immediately
- The stack is deleted for safety
- The change set is paused until rerun
= The service runs independently of the client.
? A job fails on an unchanged template. Which option addresses it?
+ `--no-fail-on-empty-changeset`
- `--disable-rollback`
- `--force-upload`
- `--capabilities CAPABILITY_IAM`
= Nothing to change should not be an error.
? Why use a separate CloudFormation service role in pipelines?
+ Resource permissions are kept apart from the pipeline identity
- It makes the deployment run in parallel across regions
- It removes the need for any credentials in the CI job
- It allows templates larger than the direct upload limit
= The pipeline only needs to drive CloudFormation and pass the role.

@@ cloudformation-iac-zero-hero-m09-troubleshooting-failures
summary: Read events, keep failed resources for inspection and recover stacks stuck in rollback or deletion.
minutes: 45
== overview
CloudFormation failures look alarming because one error produces dozens of events and an automatic rollback. The method is always the same: find the current stack status, find the first failure, fix the cause, then recover the stack.

Recovery is the part that needs care. Some statuses allow an update, some only deletion, and `UPDATE_ROLLBACK_FAILED` allows neither until the rollback is completed.

Do not fix a stuck stack by deleting resources at random in other consoles. That widens the gap between the stack's record and reality, which is what usually caused the stuck state.

Knowing which recovery commands a status permits saves you from the worst outcome, which is deleting a production stack because nothing else seemed to work.
== how
Every operation emits events with a status and reason. Pre-deployment validation catches some errors, such as invalid properties or name conflicts, before provisioning; `describe-events` lists those results. Everything else surfaces when a resource handler calls the service.

On failure CloudFormation rolls back by default. `--disable-rollback` preserves successfully created resources and leaves the stack in a FAILED state that you can update again or roll back. If a rollback itself cannot complete, `continue-update-rollback` retries it, optionally skipping resources that cannot be restored; skipped resources are marked complete in the record although reality may differ.

Instances configured with `CreationPolicy` must send a signal with `cfn-signal`, or the stack waits until timeout.

| Status | What you can do |
|---|---|
| `ROLLBACK_COMPLETE` | Delete only |
| `UPDATE_ROLLBACK_COMPLETE` | Update again |
| `UPDATE_ROLLBACK_FAILED` | Continue rollback |
| `DELETE_FAILED` | Retry, retain resources or force delete |

> [!GOTCHA] After `continue-update-rollback --resources-to-skip`, the stack believes a resource is in its old state when it may not be. Reconcile it by hand before the next update.
== diagram flow | From failure to healthy stack
Status :: identify which failed state you are in
First error :: oldest failed event gives the cause
Fix :: repair permission, value or dependency
Recover :: continue rollback, update or delete
Reconcile :: check drift on affected resources
== walkthrough
Find the root error, keep a failed deployment for inspection, and unstick a rollback.
== example Show only failures, oldest last
```bash
$ aws cloudformation describe-stack-events --stack-name shop --query "StackEvents[?contains(ResourceStatus,'FAILED')].[Timestamp,LogicalResourceId,ResourceStatusReason]" --output text
2026-12-29T10:04:12Z	Cache	Resource creation cancelled
2026-12-29T10:04:11Z	Queue	Resource creation cancelled
2026-12-29T10:04:10Z	Api	Resource handler returned message: "User: arn:aws:sts::111122223333:assumed-role/cfn-exec/... is not authorized to perform: lambda:CreateFunction ..."
```
== example Keep resources while debugging
```bash
$ aws cloudformation deploy --template-file shop.yaml --stack-name shop-test --disable-rollback

Waiting for changeset to be created..
Waiting for stack create/update to complete

Failed to create/update the stack. Run the following command
to fetch the list of events leading up to the failure
aws cloudformation describe-stack-events --stack-name shop-test
```
== example Finish a stuck rollback
```bash
$ aws cloudformation continue-update-rollback --stack-name shop --resources-to-skip LegacyTopic
$ aws cloudformation wait stack-rollback-complete --stack-name shop
$ aws cloudformation describe-stacks --stack-name shop --query 'Stacks[0].StackStatus' --output text
UPDATE_ROLLBACK_COMPLETE
```
== fail Stack in UPDATE_ROLLBACK_FAILED
cause: During rollback CloudFormation could not restore a resource, often because it was deleted or changed outside the stack, or permissions are missing.
fix: Repair the cause (recreate the missing item, grant access) and continue the rollback. Skip a resource only if it cannot be repaired.
check: aws cloudformation describe-stack-events --stack-name shop --query "StackEvents[?ResourceStatus=='UPDATE_FAILED'].[LogicalResourceId,ResourceStatusReason]" --output text
```output
LegacyTopic	Resource handler returned message: "Topic does not exist ..."
```
== fail "Failed to receive 1 resource signal(s) within the specified duration"
cause: The instance never ran `cfn-signal`: user data failed earlier, there was no route to the CloudFormation endpoint, or the timeout was too short.
fix: Recreate with rollback disabled and read the boot logs on the instance. Make user data signal failure as well as success.
check: tail -n 3 /var/log/cloud-init-output.log
```output
/var/lib/cloud/instance/scripts/part-001: line 4: /opt/aws/bin/cfn-signal: No such file or directory
...
```
== fail Stack stuck in DELETE_FAILED
cause: A resource cannot be removed: a non-empty bucket, a security group still attached to an interface created elsewhere, or a custom resource whose function no longer answers.
fix: Remove the blocker and delete again, or delete with `--retain-resources` for the named logical IDs. `--deletion-mode FORCE_DELETE_STACK` removes the stack and leaves undeletable resources behind for you to clean up.
check: aws ec2 describe-network-interfaces --filters Name=group-id,Values=sg-0aaa1111bbbb2222c --query 'NetworkInterfaces[].Description'
```output
[
    "AWS Lambda VPC ENI-..."
]
```
== practice
Create a stack with a topic and a queue, delete the topic from the SNS console, then push an update that changes the topic and also includes an invalid resource so it fails. Recover the stack to a status that accepts updates, then run drift detection. You are done when drift is `IN_SYNC` after a final update.
== real
Teams keep a runbook per status and restrict `continue-update-rollback` with skips to people who will reconcile afterwards. The recurring root causes are permissions of the service role, service quotas and names that already exist. Setting a rollback trigger on a CloudWatch alarm lets a deployment undo itself when the application breaks although every resource succeeded.
== takeaways
- Status decides which recovery actions exist.
- Read the oldest failure; the rest is fallout.
- Skipping or retaining leaves cleanup that is yours.
- Signal failures from user data so you do not wait for timeouts.

> [!TIP] Reproduce failures in a throwaway copy with `--disable-rollback`, where you can inspect the half-built resources calmly.
== quiz
? Which status requires `continue-update-rollback`?
+ UPDATE_ROLLBACK_FAILED
- UPDATE_ROLLBACK_COMPLETE
- ROLLBACK_COMPLETE
- CREATE_COMPLETE
= The rollback itself did not finish.
? What is the cost of skipping a resource during continued rollback?
+ The stack record may no longer match the real resource
- The resource is deleted permanently from the account
- The whole stack loses the ability to be updated again
- All parameters are reset to their template defaults
= You must reconcile it.
? A stack waits an hour then fails on missing signals. Where do you look?
+ Boot logs on the instance for user data errors
- The S3 bucket holding the CloudFormation template
- The export list of the region for name conflicts
- The IAM credential report of the root account
= The instance never reported.
? What does `--disable-rollback` give you?
+ Successfully created resources remain for inspection
- Failed resources are retried until they succeed
- The stack can no longer be deleted by anyone
- Errors are ignored and the stack reports success
= The state is preserved for debugging.
? Why is the newest failed event often unhelpful?
+ It is usually a cancellation caused by an earlier failure
- Events are written with a delay of several hours
- The newest events contain only stack parameter values
- AWS removes reasons from events after one minute
= The first failure triggered the rest.

@@ cloudformation-iac-zero-hero-m10-enterprise-landing-zones
summary: Design a multi-account foundation and keep its baseline deployed and protected with Organizations and StackSets.
minutes: 45
== overview
A landing zone is the prepared environment that new workloads arrive in: an account structure, identity, central logging, network connectivity and guardrails. It exists so that the hundredth account is as safe as the first without a week of manual setup.

AWS Control Tower provides a managed version. CloudFormation, StackSets and Organizations are the pieces underneath, and what you use to add your own baseline.

A company with two accounts does not need a full landing zone. Start with separate production and non-production accounts, central audit logs and single sign-on, and add structure when more teams arrive.

The design decisions made here, especially the OU tree and what each guardrail forbids, are hard to change after hundreds of accounts depend on them, so keep them few and explainable.
== how
Organizations arranges accounts into organisational units (OUs). Service control policies (SCPs) on an OU set the maximum permissions in member accounts; they grant nothing and do not restrict the management account. Dedicated accounts typically hold log archives, audit tooling and shared networking.

Baselines are delivered by service-managed StackSets targeting OUs with auto-deployment, so a new account receives roles, recorders and alarms on arrival. An SCP then protects those resources from local administrators, with an exception for the roles that deploy them; service-managed StackSet execution roles are named `stacksets-exec-*`.

Control Tower adds controls that are preventive (SCPs and related policies), detective (Config rules) or proactive (CloudFormation Hooks).

| Layer | Mechanism | Stops or reports |
|---|---|---|
| Permission ceiling | SCP | Stops API calls |
| Pre-provision check | Hooks | Stops non-compliant resources |
| After the fact | Config rules | Reports them |
| Baseline resources | StackSets | Creates and updates them |

> [!GOTCHA] An SCP that denies all changes to baseline roles also blocks the StackSet that manages them. Without the exception for its execution role, your next baseline update fails in every account.
== diagram map | Landing zone parts | Organization
Management account :: billing and organisation settings only
Security OU :: log archive and audit accounts
Infrastructure OU :: shared networking and tooling
Workload OUs :: separate production and non-production
Baseline StackSets :: applied to OUs automatically
Guardrails :: SCPs, hooks and config rules
== walkthrough
A baseline template, the SCP that protects it, and a look at where baseline instances are not current.
== example Baseline role every account receives
```yaml
Parameters:
  AuditAccountId:
    Type: String
    AllowedPattern: "^[0-9]{12}$"
Resources:
  AuditRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: org-audit-readonly
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal:
              AWS: !Sub "arn:aws:iam::${AuditAccountId}:root"
            Action: sts:AssumeRole
      ManagedPolicyArns:
        - arn:aws:iam::aws:policy/SecurityAudit
```
== example SCP protecting it from change
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Deny",
    "Action": ["iam:DeleteRole", "iam:UpdateRole", "iam:UpdateAssumeRolePolicy",
               "iam:PutRolePolicy", "iam:AttachRolePolicy", "iam:DetachRolePolicy",
               "iam:DeleteRolePolicy"],
    "Resource": "arn:aws:iam::*:role/org-audit-readonly",
    "Condition": {"ArnNotLike": {"aws:PrincipalArn": "arn:aws:iam::*:role/stacksets-exec-*"}}
  }]
}
```
== example Check baseline coverage
```bash
$ aws cloudformation list-stack-instances --stack-set-name org-baseline --query "Summaries[].Status" --output text | tr '\t' '\n' | sort | uniq -c
     41 CURRENT
      2 OUTDATED
```
== fail A new account has no baseline
cause: The account is in an OU the StackSet does not target, is still at the organisation root, or auto-deployment is disabled.
fix: Move the account into a targeted OU and enable auto-deployment on the StackSet.
check: aws cloudformation describe-stack-set --stack-set-name org-baseline --query StackSet.AutoDeployment
```output
{
    "Enabled": false
}
```
== fail "with an explicit deny in a service control policy"
cause: A guardrail on the OU blocks an action the deployment needs, such as creating resources in a disallowed region.
fix: Read which SCP applies to the account, then either change the deployment or change the guardrail through its review process. IAM permissions in the account cannot override it.
check: aws organizations list-policies-for-target --target-id 222233334444 --filter SERVICE_CONTROL_POLICY --query 'Policies[].Name'
```output
[
    "FullAWSAccess",
    "deny-unapproved-regions"
]
```
== fail Baseline rollout stops at one account
cause: That account already has a resource with the same fixed name from earlier manual setup, and failure tolerance is zero.
fix: Remove or import the conflicting resource in that account and rerun the update operation.
check: aws iam get-role --role-name org-audit-readonly --query Role.CreateDate --output text
```output
2024-03-11T08:21:45+00:00
```
== practice
In a test organisation, create a `sandbox` OU, deploy the audit role with a service-managed StackSet with auto-deployment, and attach the SCP. Verify that an administrator in a sandbox account receives an explicit deny when detaching the policy from the role, while a StackSet update that changes a tag on the role succeeds.
== real
The landing zone is a product with releases: baseline changes go to a sandbox OU, then non-production, then production. Control Tower users add customisations through pipelines such as Customizations for AWS Control Tower, and do not edit Control Tower's own stacks, which it may overwrite. The long-term work is exceptions: every account that needs one should have an owner and an end date.
== takeaways
- Accounts are the strongest isolation boundary; OUs carry policy.
- SCPs limit, they never grant.
- StackSets with auto-deployment give new accounts the baseline.
- Protect baseline resources without locking out their deployer.

> [!TIP] Keep the management account empty of workloads and baseline experiments, because SCPs cannot restrain anything there.
== quiz
? What does a service control policy do?
+ Caps the permissions available in member accounts
- Grants permissions to every user in an account
- Deploys resources into each account of an OU
- Records configuration changes for later audit
= An identity still needs its own IAM allow.
? An SCP does not restrict which account?
+ The management account
- The log archive account
- The newest workload account
- The delegated admin member account
= That is why workloads should not live there.
? How does a new account get the baseline without manual work?
+ A StackSet with auto-deployment targeting its OU
- A nested stack in the management account template
- A cross-stack export imported by the new account
- A change set executed by the account owner
= Joining the OU triggers deployment.
? A baseline update fails everywhere after adding a protective SCP. Likely cause?
+ The SCP also denies the StackSet execution role
- SCPs prevent all CloudFormation operations by design
- StackSets cannot update IAM roles after creation
- The audit account ID parameter was removed by AWS
= Exempt the deploying principal.
? Which control reports a problem after the resource exists?
+ A Config rule
- A service control policy
- A CloudFormation hook
- A capability flag
= The others act before creation.
