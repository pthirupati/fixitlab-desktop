@@ packer-images-zero-hero-m01-packer-workflow-and-builders
summary: Build your first AMI with Packer and follow what the builder creates, snapshots and deletes on the way.
minutes: 30
== overview
Packer turns a written description of a machine into a reusable machine image: an Amazon Machine Image (AMI), an Azure managed image, a Google Compute image, a Docker image and so on. Without it, images are usually made by launching a server, installing things by hand and clicking "create image". Nobody can say later what is inside, and nobody can rebuild it when the base operating system is patched.

With Packer the image is defined in HCL files that live in Git. `packer build` launches a temporary machine, configures it, captures it and removes the temporary pieces. Servers then boot with software already installed, so scale-out is faster and every instance starts from the same bits.

Do not reach for Packer when the difference between servers is only configuration that changes hourly, or when your workload is fully containerised and the hosts are a vendor-provided node image you never customise.
== how
A template has three main parts. The `packer` block declares required plugins. A `source` block describes one builder: where to build and from which base image. A `build` block picks one or more sources and lists what to do to them.

Builders are not part of the Packer binary. They ship as plugins that `packer init` downloads from the `required_plugins` list into the plugin directory under your Packer configuration folder.

For `amazon-ebs` the data path is: find the source AMI, create a temporary key pair and security group, launch an EC2 instance, connect over SSH (the communicator), run provisioners, stop the instance, call CreateImage, wait until the AMI is available, then terminate the instance and delete the key pair and group. The result is an AMI registration plus EBS snapshots in your account. Packer keeps no state file: it does not remember earlier builds, and it never deletes old AMIs.

| Command | What it does | Touches the cloud |
|---|---|---|
| `packer init` | Downloads required plugins | No |
| `packer fmt` | Rewrites files to canonical style | No |
| `packer validate` | Checks syntax and configuration | Normally no |
| `packer build` | Runs builders and provisioners | Yes, and costs money |

> [!GOTCHA] All `*.pkr.hcl` files in a directory are loaded together when you pass `.`. An experimental second `source` file left in the folder becomes part of the template and can break validation of the good one.
== diagram flow | Life of one amazon-ebs build
Lookup :: resolve the base AMI from the filter
Temporary resources :: key pair, security group and instance are created
Provision :: Packer connects over SSH and runs your steps
Capture :: instance is stopped and an AMI is registered
Cleanup :: instance, group and key pair are removed
== walkthrough
First the template for a small Ubuntu image, then the commands you run against it, in order.
== example A minimal AMI template
Save as `web.pkr.hcl`. The owner `099720109477` is Canonical's AWS account, which stops a look-alike AMI from another account matching the filter.
```hcl
packer {
  required_plugins {
    amazon = {
      source  = "github.com/hashicorp/amazon"
      version = "~> 1.3"
    }
  }
}

source "amazon-ebs" "ubuntu" {
  region        = "us-east-1"
  instance_type = "t3.micro"
  ssh_username  = "ubuntu"
  ami_name      = "web-base-{{timestamp}}"

  source_ami_filter {
    filters = {
      name                = "ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"
      root-device-type    = "ebs"
      virtualization-type = "hvm"
    }
    owners      = ["099720109477"]
    most_recent = true
  }
}

build {
  sources = ["source.amazon-ebs.ubuntu"]

  provisioner "shell" {
    inline = [
      "cloud-init status --wait",
      "sudo apt-get update",
      "sudo apt-get install -y nginx",
    ]
  }
}
```
== example Initialise and validate
```bash
$ packer init .
Installed plugin github.com/hashicorp/amazon v1.3.9 in "/home/ops/.config/packer/plugins/github.com/hashicorp/amazon/..."
$ packer validate .
The configuration is valid.
```
== example Build and read the artifact
```bash
$ packer build web.pkr.hcl
amazon-ebs.ubuntu: output will be in this color.

==> amazon-ebs.ubuntu: Prevalidating AMI Name: web-base-1798545600
==> amazon-ebs.ubuntu: Creating temporary keypair: packer_6772...
==> amazon-ebs.ubuntu: Launching a source AWS instance...
==> amazon-ebs.ubuntu: Waiting for SSH to become available...
==> amazon-ebs.ubuntu: Connected to SSH!
==> amazon-ebs.ubuntu: Stopping the source instance...
==> amazon-ebs.ubuntu: Creating AMI web-base-1798545600 from instance i-0aaa1111bbbb2222c
==> amazon-ebs.ubuntu: Terminating the source AWS instance...
Build 'amazon-ebs.ubuntu' finished after 4 minutes 11 seconds.

==> Builds finished. The artifacts of successful builds are:
--> amazon-ebs.ubuntu: AMIs were created:
us-east-1: ami-0123456789abcdef0
```
== fail Missing plugins error on a fresh machine
cause: The template declares a builder whose plugin has never been downloaded on this host or CI runner. The error reads "The following plugins are required, but not installed" and asks whether you ran packer init.
fix: Run `packer init .` before validate or build. In CI make it an explicit step and cache the plugin directory.
check: packer plugins installed
```output
(no amazon plugin listed)
```
== fail Build sits at "Waiting for SSH" and ends with a timeout
cause: Packer cannot reach port 22. Typical reasons are a private subnet with no route from the build host, no public IP, a network ACL, or the wrong `ssh_username` for the distribution.
fix: Set `subnet_id` and `associate_public_ip_address` as needed, or use `ssh_interface = "session_manager"` with an instance profile that allows Systems Manager. Use `ubuntu` for Ubuntu images and `ec2-user` for Amazon Linux.
check: PACKER_LOG=1 packer build web.pkr.hcl
```output
... [DEBUG] TCP connection to SSH ip/port failed: dial tcp 203.0.113.10:22: i/o timeout
```
== fail "VPCIdNotSpecified: No default VPC for this user"
cause: No `vpc_id` or `subnet_id` is set and the account or region has had its default VPC removed, which many organisations do on purpose.
fix: Set `vpc_id` and `subnet_id`, or a `subnet_filter` that selects a build subnet by tag.
check: aws ec2 describe-vpcs --filters Name=is-default,Values=true --query Vpcs --region us-east-1
```output
[]
```
== practice
Build the template above in a sandbox account, then change `ssh_username` to `ec2-user` and build again. Watch where the second build stops and confirm in the EC2 console that Packer still terminates the temporary instance. You have succeeded when the first run lists an AMI ID, the second ends in an authentication or timeout error, and `aws ec2 describe-instances --filters Name=instance-state-name,Values=running` shows no leftover builder. Deregister the AMI and delete its snapshot afterwards.
== real
Teams keep one repository per base image family and treat the AMI as a build output, like a compiled binary. The usual costs that surprise them are orphaned snapshots from old images and builder instances left behind when a CI job is killed hard, because cleanup never runs. A scheduled sweep for instances named "Packer Builder" older than a few hours is a cheap safety net. Build time is dominated by package installation and AMI creation, so large root volumes make every build slower.
== takeaways
- A `source` says where and from what; a `build` says what to do; plugins supply the builders.
- Packer is stateless, so old AMIs and snapshots stay until your own process removes them.
- Pin the base AMI owner in `source_ami_filter`, never match on name alone.
- A build that cannot connect is a networking or username problem, not a provisioner problem.

> [!TIP] Run `packer build -on-error=ask web.pkr.hcl` while developing. When a step fails, Packer pauses before cleanup so you can inspect the live builder.
== quiz
? Where does the amazon plugin used by a template come from?
+ `packer init` downloads it from the `required_plugins` declaration
- It is compiled into the Packer binary and needs no setup step
- `packer validate` installs it silently the first time it runs
- The AWS CLI provides it and Packer finds it on the PATH
= Builders are separate plugins; init is the command that fetches them.
? A build succeeded yesterday and again today. What happened to yesterday's AMI?
+ It is still registered, because Packer does not track earlier builds
- Packer deregistered it when the new one with the same source was built
- It was overwritten in place and now holds today's content
- It moves to a pending state until you run a Packer destroy command
= Packer has no state and no destroy command, so image retention is your job.
? The log shows the instance launched, then "Waiting for SSH" until timeout. What do you check first?
+ Network path and SSH username between the build host and the instance
- Whether the shell provisioner script has a syntax error on line one
- Whether the AMI name already exists in the target region
- Whether the snapshot quota for the account has been reached
= Provisioners and AMI creation have not started yet; only the communicator has.
? Why set `owners` in `source_ami_filter`?
+ So a public AMI with a matching name from another account is not used
- So the finished AMI is automatically shared with that account
- So the build instance is billed to the publisher of the base image
- So Packer can skip SSH host key checks for that publisher
= Anyone can publish a public AMI with any name; the owner ID is the trustworthy part.
? Which command changes files on disk without contacting AWS?
+ `packer fmt`
- `packer build`
- `packer build -force`
- `packer console`
= fmt rewrites HCL to the canonical style; build creates real resources.

@@ packer-images-zero-hero-m02-provisioners-and-templates
summary: Configure images with shell, file and Ansible provisioners, and structure templates with variables and locals.
minutes: 35
== overview
A builder gives you a blank running machine. Provisioners make it yours: they copy files, run scripts and call configuration tools while the machine is up, before the image is captured. The quality of an image is decided almost entirely here.

The problem they solve is repeatability. The same ordered steps run against the same base every time, and they are reviewed like any other code. Templates add variables and locals so one definition serves several environments without copies.

Keep provisioning for things that are the same on every instance: packages, agents, kernel settings, hardening. Hostnames, environment-specific endpoints and secrets belong to boot time (cloud-init, user data, a secret store). Baking them in means rebuilding whenever they change and leaking them to anyone who can read the image.
== how
Provisioners run one after another in the order written inside the `build` block, over the communicator (SSH or WinRM). A non-zero exit stops the build, cleanup runs and no image is registered.

A `shell` provisioner uploads your inline lines or script to a temporary file on the guest and executes it. By default inline commands run with `/bin/sh -e`, so the first failing command ends the step. Each provisioner is a new session: a `cd` or `export` in one does not carry into the next.

The `file` provisioner uploads as the SSH user, so it cannot write into root-owned paths. Upload to `/tmp`, then move with `sudo`. The `ansible` provisioner runs Ansible on the Packer host and connects to the guest through a local proxy; `ansible-local` runs it on the guest, which then needs Ansible installed.

| Provisioner | Runs where | Use it for |
|---|---|---|
| `shell` | On the guest | Packages, small fixed steps |
| `file` | Host to guest | Configs, unit files, archives |
| `ansible` | Controlled from the host | Existing roles and playbooks |
| `shell-local` | On the Packer host | Calls to local tools during a build |

Input `variable` blocks take values from outside. `local` values are computed inside the template and cannot be overridden.

> [!GOTCHA] Right after boot, cloud-init may still be rewriting apt sources or holding the dpkg lock. Without `cloud-init status --wait` as the first step, package installs fail only some of the time.
== diagram flow | Order inside one build block
Wait :: cloud-init finishes first boot work
Upload :: file provisioner places configs in /tmp
Configure :: shell or Ansible installs and moves files
Clean :: logs, caches and host identity are removed
== walkthrough
The examples parameterise a web image, upload a config file the safe way and run the same build with a different value.
== example Variables, locals and three provisioners
```hcl
variable "environment" {
  type    = string
  default = "dev"
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "The environment value must be dev or prod."
  }
}

locals {
  stamp = formatdate("YYYYMMDD-hhmm", timestamp())
}

source "amazon-ebs" "web" {
  region        = "us-east-1"
  instance_type = "t3.small"
  ssh_username  = "ubuntu"
  source_ami    = "ami-0aaaabbbbccccdddd"
  ami_name      = "web-${var.environment}-${local.stamp}"
}

build {
  sources = ["source.amazon-ebs.web"]

  provisioner "shell" {
    inline = ["cloud-init status --wait"]
  }

  provisioner "file" {
    source      = "files/nginx.conf"
    destination = "/tmp/nginx.conf"
  }

  provisioner "shell" {
    execute_command  = "chmod +x {{ .Path }}; {{ .Vars }} sudo -E '{{ .Path }}'"
    environment_vars = ["DEBIAN_FRONTEND=noninteractive"]
    inline = [
      "apt-get update",
      "apt-get install -y nginx",
      "install -m 0644 /tmp/nginx.conf /etc/nginx/nginx.conf",
      "nginx -t",
    ]
  }
}
```
== example Override the variable at build time
The `-var` flag wins over the default. A value outside the list is rejected before any instance starts.
```bash
$ packer validate -var environment=qa .
Error: Invalid value for variable

  on web.pkr.hcl line 1:
   1: variable "environment" {

The environment value must be dev or prod.
...
```
== example Hand the same image to Ansible
The playbook lives beside the template. Ansible runs on the build host, so it must be installed there and the `github.com/hashicorp/ansible` plugin declared. The output below is from `packer build -var environment=prod .`.
```hcl
provisioner "ansible" {
  playbook_file   = "ansible/web.yml"
  user            = "ubuntu"
  extra_arguments = ["--extra-vars", "env=${var.environment}"]
}
```
```output
...
==> amazon-ebs.web: Provisioning with Ansible...
    amazon-ebs.web: PLAY [Configure web image] ****************************
    amazon-ebs.web: TASK [Install nginx] **********************************
    amazon-ebs.web: ok: [default]
...
```
== fail "Script exited with non-zero exit status: 100. Allowed exit codes are: [0]"
cause: A command in a shell provisioner failed. Status 100 is what apt-get returns for errors such as a locked dpkg database or an unknown package.
fix: Read the lines above the message for the real error. Add `cloud-init status --wait` first and run `apt-get update` before installing. Do not hide the failure with `|| true`.
check: packer build -on-error=ask .
```output
E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 1423 (apt-get)
```
== fail file provisioner fails with "Permission denied"
cause: The upload runs as the unprivileged SSH user and the destination is a root-owned directory such as /etc.
fix: Upload to /tmp and move the file with `sudo install`, which also sets owner and mode in one step.
check: ssh ubuntu@203.0.113.10 'ls -ld /etc/nginx'
```output
drwxr-xr-x 8 root root 4096 Dec  1 10:00 /etc/nginx
```
== fail A later step cannot find a variable exported earlier
cause: Each shell provisioner is a separate script and session, so environment changes and the working directory are lost between them.
fix: Pass values with `environment_vars` on each provisioner that needs them, or keep dependent commands in one script.
check: packer build -debug .
```output
==> amazon-ebs.web: Pausing after run of step 'StepProvision'. Press enter to continue.
```
== practice
Add a second config file, a systemd drop-in for nginx, using the upload-then-install pattern, and end the build with a step that runs `systemctl is-enabled nginx`. Then break `nginx.conf` with a missing semicolon. The task is done when the good build prints `enabled` and registers an AMI, and the broken one stops at `nginx -t` with no AMI created (check with `aws ec2 describe-images --owners self`).
== real
Teams that already run Ansible reuse their roles for images, so servers built at boot and servers built into images stay identical. The trade-off is speed and dependencies on the build runner. Shell scripts are fine up to a few dozen lines; beyond that, missing idempotence and error handling hurt. A common failure at scale is unpinned packages: two builds a week apart produce different versions and nobody notices until one misbehaves. Record installed package versions as a build output so the difference is visible.
== takeaways
- Provisioners run in order and the first failure means no image.
- Upload to a writable path, then move into place with sudo.
- `variable` is the outside interface, `local` is computed inside.
- Bake what is common to all instances; inject environment data at boot.

> [!TIP] Put a validation command of the service you configure (`nginx -t`, `sshd -t`, `systemd-analyze verify`) as the last line of its step, so a bad config fails the build instead of the server.
== quiz
? Two shell provisioners: the first runs `cd /opt/app`, the second runs `./install.sh`. What happens?
+ The second runs from the default directory and does not find the script
- The second runs in /opt/app because the session is reused by Packer
- Packer merges the two into one script and both commands succeed
- The build stops at validate because relative paths are rejected
= Every provisioner is a new session, so the working directory is not kept.
? Which value can be changed with `-var` on the command line?
+ One declared in a `variable` block
- One declared in a `locals` block
- The plugin version in `required_plugins`
- The label of a `source` block
= Only input variables accept outside values.
? A file provisioner to /etc/app.conf fails. What is the usual correct change?
+ Upload to /tmp and install it into /etc with a sudo shell step
- Set `ssh_username` to root on the public Ubuntu base image
- Replace the file provisioner with a second source block
- Add `chmod 777 /etc` before the upload step runs
= The upload uses the SSH user; keep that and elevate only for the move.
? Package installation fails in one build out of five with a dpkg lock error. Why?
+ First-boot jobs are still running apt when the provisioner starts
- Packer runs provisioners in parallel and they collide on apt
- The AMI name collides with the previous build in the region
- The temporary security group blocks the package mirror port
= Waiting for cloud-init removes the race.
? Where should a per-environment database URL go?
+ Boot-time configuration such as user data or a parameter store
- A provisioner that writes it into /etc during the image build
- The AMI name, parsed by the application when it starts
- A `locals` block so that it cannot be overridden later
= Values that differ per deployment should not require a new image.

@@ packer-images-zero-hero-m03-multi-cloud-amis
summary: Produce matching images for AWS, Azure and Google Cloud from one build block, and copy AMIs across regions.
minutes: 40
== overview
Organisations running in more than one cloud or region need "the same server" everywhere. An image ID is local: an AMI exists in one region, an Azure image in a subscription and location, a Google image in a project. Packer lets one `build` block list several sources and run the same provisioners on each, so the software layer is defined once.

This matters when a security fix must reach every platform in one change, and when disaster recovery needs images already present in the second region rather than copied during an outage.

It does not make the clouds identical. Base distributions, default users, guest agents and disk layouts differ. If you only run in one region of one provider, multi-source templates add build time and credentials to manage for no gain.
== how
Each `source` is a separate builder with its own plugin, credentials and fields. `packer build` starts the listed sources in parallel; `-parallel-builds` limits that and `-only` or `-except` selects a subset. Each build succeeds or fails on its own, and the command exits non-zero if any fails, so a run can leave you with two images out of three.

Provisioners apply to every source unless narrowed with `only` or `except`, or customised with an `override` block keyed by source name. Inside a provisioner, `source.type` and `source.name` tell you which build you are in.

For AWS, one region builds and `ami_regions` copies the finished AMI to others. Copies are separate AMIs with different IDs and their own snapshots, billed separately. Encrypted AMIs need a key in each destination, given by `region_kms_key_ids`.

| Source type | Base image selector | Typical login | Extra step before capture |
|---|---|---|---|
| `amazon-ebs` | `source_ami_filter` | `ubuntu` | cloud-init clean |
| `azure-arm` | publisher, offer, sku | set by Packer | `waagent -deprovision+user` |
| `googlecompute` | `source_image_family` | your choice | cloud-init or guest cleanup |

> [!GOTCHA] Azure Linux images must be generalised with the deprovision command as the very last provisioner. Skip it and VMs created from the image can fail to provision.
== diagram map | One template, three targets | build block
AWS source :: AMI in us-east-1, then regional copies
Azure source :: managed image in a resource group
Google source :: image published into an image family
Shared provisioners :: the same packages and hardening everywhere
Manifest :: records the ID each target produced
== walkthrough
The template builds two targets and limits one cleanup step to Azure. The commands then build one target and list the result.
== example Two sources, one software definition
```hcl
source "amazon-ebs" "base" {
  region        = "us-east-1"
  ami_regions   = ["us-west-2", "eu-west-1"]
  instance_type = "t3.micro"
  ssh_username  = "ubuntu"
  source_ami    = "ami-0aaaabbbbccccdddd"
  ami_name      = "base-{{timestamp}}"
}

source "azure-arm" "base" {
  use_azure_cli_auth                = true
  os_type                           = "Linux"
  image_publisher                   = "Canonical"
  image_offer                       = "ubuntu-24_04-lts"
  image_sku                         = "server"
  location                          = "eastus"
  vm_size                           = "Standard_B2s"
  managed_image_resource_group_name = "rg-images"
  managed_image_name                = "base-{{timestamp}}"
}

build {
  sources = ["source.amazon-ebs.base", "source.azure-arm.base"]

  provisioner "shell" {
    script          = "scripts/base.sh"
    execute_command = "chmod +x {{ .Path }}; {{ .Vars }} sudo -E '{{ .Path }}'"
  }

  provisioner "shell" {
    only            = ["azure-arm.base"]
    execute_command = "chmod +x {{ .Path }}; {{ .Vars }} sudo -E sh '{{ .Path }}'"
    inline          = ["/usr/sbin/waagent -force -deprovision+user && export HISTSIZE=0 && sync"]
  }
}
```
== example Build only the AWS side and see the copies
```bash
$ packer build -only=amazon-ebs.base .
...
==> amazon-ebs.base: Copying/Modifying AMI in other regions
...
==> Builds finished. The artifacts of successful builds are:
--> amazon-ebs.base: AMIs were created:
eu-west-1: ami-0eeee1111eeee1111
us-east-1: ami-0aaaa2222aaaa2222
us-west-2: ami-0bbbb3333bbbb3333
```
== example Confirm a copy is usable in the second region
```bash
$ aws ec2 describe-images --region us-west-2 --image-ids ami-0bbbb3333bbbb3333 --query 'Images[].[Name,State]' --output text
base-1798545600	available
```
== fail One target fails and the pipeline is red although images were created
cause: Builds are independent. A quota or permission problem in one cloud does not stop the others, and Packer exits non-zero for the whole command.
fix: Fix the failing target and rerun only that one with `-only`. Make promotion wait for all required targets so consumers never see a partial set.
check: packer build -only=azure-arm.base .
```output
Build 'azure-arm.base' errored after 1 minute 2 seconds: ...
```
== fail "ResourceNotReady: exceeded wait attempts" during a region copy
cause: Copying a large or encrypted AMI took longer than the builder's default polling window.
fix: Add an `aws_polling` block to the source with a longer `delay_seconds` and higher `max_attempts`.
check: aws ec2 describe-images --region eu-west-1 --owners self --query 'Images[].State'
```output
[
    "pending"
]
```
== fail Encrypted AMI copy fails with a KMS error in one region
cause: `kms_key_id` names a key that exists only in the build region, or the build role cannot use the destination key.
fix: Provide `region_kms_key_ids` with one key per destination region and grant the role the KMS permissions for each.
check: aws kms describe-key --key-id alias/ami --region eu-west-1
```output
An error occurred (NotFoundException) when calling the DescribeKey operation: Alias arn:aws:kms:eu-west-1:111122223333:alias/ami is not found.
```
== practice
Take the AWS source and add `ami_regions` with one extra region. Add a `post-processor "manifest"` to the build. Verify success by finding two region and AMI ID pairs in the manifest's `artifact_id` and confirming both AMIs report `available`. Then remove both AMIs and their snapshots in both regions, and note that deleting one did not touch the other.
== real
Most teams do not build for three clouds from one job. They share the provisioning scripts and run a pipeline per platform with its own credentials, so an Azure outage does not block an AWS security patch. For regions, copying is cheaper and more consistent than building separately in each, but every copy adds snapshot storage and deregistration work. For accounts inside AWS, sharing with `ami_users` or `ami_org_arns` avoids copies; shared encrypted AMIs also need the KMS key shared.
== takeaways
- Image IDs are local to region, subscription or project; copies are new images.
- Sources build in parallel and fail independently.
- Narrow platform-specific steps with `only`, keep everything else common.
- Azure needs deprovisioning last; other clouds have their own identity cleanup.

> [!TIP] Give every copy the same tags (version, git commit, build date) so you can find "the same image" across regions without a lookup table.
== quiz
? A build lists three sources and one fails on quota. What is the outcome?
+ The other two can still finish, and the command exits with failure
- All three are cancelled and their temporary resources are kept
- Packer retries the failed one in another cloud automatically
- The command exits successfully because most builds worked
= Each source is its own build; the exit status reflects any failure.
? What does `ami_regions` produce?
+ Separate AMIs in each listed region with their own IDs and snapshots
- One global AMI ID that every listed region can launch from
- A separate full build instance that is provisioned in each region
- A share permission so other regions can read the original snapshot
= It copies after the build; nothing is provisioned again.
? How do you run a cleanup step on the Azure build only?
+ Set `only = ["azure-arm.base"]` on that provisioner
- Put the step inside the `source "azure-arm"` block
- Create a second `packer` block for Azure
- Name the script file with an `azure_` prefix
= Provisioners live in the build block and are filtered with only or except.
? Where must the Azure deprovision command sit?
+ As the final provisioner for the Azure build
- As the first provisioner, before packages
- In `required_plugins` as a plugin option
- In the manifest post-processor settings
= It removes the provisioning user and state, so nothing should run after it.
? A copy to eu-west-1 of an encrypted AMI fails on the key. Why is that plausible?
+ KMS keys are regional and the destination needs its own key
- Encrypted AMIs can never be copied between two regions
- Packer copies only unencrypted snapshots by design
- The source AMI filter is evaluated again in eu-west-1
= Supply a key per destination with region_kms_key_ids.

@@ packer-images-zero-hero-m04-golden-image-pipelines
summary: Layer a company base image under application images and publish each result where deployments can find it.
minutes: 40
== overview
A golden image is an approved base that other teams build on: patched operating system, monitoring and security agents, hardening, company certificates. A pipeline produces it on a schedule and on change, so "which image should I use" has one current answer.

Without this, every team starts from the vendor image and installs agents differently. A kernel vulnerability then becomes dozens of separate jobs. With layering, the base is patched once, application images are rebuilt on top, and fleets are rolled.

Do not create a golden image nobody owns. An unmaintained "approved" image is worse than the vendor's, because teams trust it while it ages. If you cannot commit to a rebuild cadence, use the vendor images with boot-time configuration.
== how
The pipeline has two layers. The base build selects the vendor AMI with a filter and applies the common steps. The application build selects the latest approved base with an `amazon-ami` data source and adds only the application.

The link between them is metadata. The base build tags its AMI and records the ID, typically through the `manifest` post-processor, which writes JSON containing `artifact_id` as `region:ami-id`. A pipeline step then publishes the approved ID to an SSM parameter. Consumers read the parameter instead of hardcoding an ID. A parameter of data type `aws:ec2:image` is checked by AWS to be a real AMI.

| Lookup method | How consumers find the image | Weakness |
|---|---|---|
| Hardcoded AMI ID | Copied into code | Goes stale immediately |
| Name or tag filter, most recent | Queried at build or plan time | Picks up untested images |
| SSM parameter | Stable name, value updated by pipeline | One more thing to publish |
| HCP Packer channel | Channel points to a version | Requires HCP service |

Data sources are evaluated when the template is loaded for a build, so the application build resolves "latest" at that moment.

> [!GOTCHA] A filter with `most_recent = true` on a name pattern also matches a base image that is still being tested or that failed tests after registration. Filter on an approval tag, or read the promoted parameter.
== diagram flow | From vendor image to running service
Vendor AMI :: published by the distribution
Base build :: agents, patches and hardening added
Approval :: tests pass and the ID is published
App build :: application installed on the approved base
Rollout :: launch template picks up the new ID
== walkthrough
The examples look up the approved base, record the build output and publish it under a stable name.
== example Application build on top of the approved base
```hcl
data "amazon-ami" "golden" {
  region      = "us-east-1"
  owners      = ["self"]
  most_recent = true
  filters = {
    name           = "golden-ubuntu-*"
    "tag:approved" = "true"
  }
}

source "amazon-ebs" "api" {
  region        = "us-east-1"
  instance_type = "t3.small"
  ssh_username  = "ubuntu"
  source_ami    = data.amazon-ami.golden.id
  ami_name      = "api-{{timestamp}}"
  tags = {
    base_ami = data.amazon-ami.golden.id
    service  = "api"
  }
}

build {
  sources = ["source.amazon-ebs.api"]

  provisioner "shell" {
    script          = "scripts/install-api.sh"
    execute_command = "chmod +x {{ .Path }}; {{ .Vars }} sudo -E '{{ .Path }}'"
  }

  post-processor "manifest" {
    output = "manifest.json"
  }
}
```
== example Extract the new ID from the manifest
The manifest appends one entry per build, so select the entry of the last run.
```bash
$ jq -r '.last_run_uuid as $u | .builds[] | select(.packer_run_uuid==$u) | .artifact_id' manifest.json
us-east-1:ami-0ccc4444ccc4444cc
```
== example Publish it and read it back
```bash
$ aws ssm put-parameter --name /images/api/approved --type String --data-type aws:ec2:image --value ami-0ccc4444ccc4444cc --overwrite
{
    "Version": 7,
    "Tier": "Standard"
}
$ aws ssm get-parameter --name /images/api/approved --query Parameter.Value --output text
ami-0ccc4444ccc4444cc
```
== fail "Your query returned no results" from the amazon-ami data source
cause: No image matches all filters: the approval tag was never applied, the build runs in another region, or `owners = ["self"]` excludes an image shared from the image account.
fix: Set `owners` to the publishing account ID and confirm the region. Tags on a shared AMI are not visible to the consuming account, so consumers in other accounts need a name filter or a published parameter.
check: aws ec2 describe-images --owners self --filters Name=tag:approved,Values=true --query 'Images[].Name' --region us-east-1
```output
[]
```
== fail Instances keep launching the old image after a new build
cause: The launch template or infrastructure code holds a fixed AMI ID, or running instances were never replaced. A new image changes nothing by itself.
fix: Reference the parameter in the launch template as `resolve:ssm:/images/api/approved` and trigger an Auto Scaling instance refresh.
check: aws ec2 describe-launch-template-versions --launch-template-name api --versions '$Default' --query 'LaunchTemplateVersions[].LaunchTemplateData.ImageId'
```output
[
    "ami-0aaaa2222aaaa2222"
]
```
== fail Old AMIs pile up and snapshot cost grows every month
cause: Each rebuild registers a new AMI and nothing removes superseded ones.
fix: Set `deprecate_at` on the source and run a scheduled job that deregisters images past retention, then deletes their snapshots, skipping any ID still referenced by a launch template or running instance.
check: aws ec2 describe-images --owners self --query 'length(Images)'
```output
214
```
== practice
Build a small base image, tag it `approved=true` with `aws ec2 create-tags`, then build an application image using the data source. Verify that the application AMI's `base_ami` tag equals the base AMI ID. Remove the approval tag and rebuild: the run must fail at the lookup, before any instance launches.
== real
A weekly scheduled base rebuild plus an on-demand path for urgent patches is a common pattern. The hard part is not building but rolling: application teams must rebuild and redeploy, so platform teams track the age of the base behind each running instance and chase the outliers. Keep the base small. Every agent added there is one that a failing vendor repository can use to block all builds in the company.
== takeaways
- Layering separates the platform team's cadence from the application team's.
- Publish an approved ID under a stable name; do not let consumers guess "latest".
- Record the base AMI on every derived image so exposure can be traced.
- A new image reaches production only through instance replacement.

> [!TIP] Store the git commit and base AMI as tags on both the AMI and its snapshots using `tags` and `snapshot_tags`, so cleanup jobs can reason about either.
== quiz
? Why publish the approved AMI ID to a parameter instead of letting consumers search by name?
+ Consumers only move to an image after the pipeline has approved it
- Parameters make the instance boot faster than a name search
- AWS forbids name filters on images owned by your account
- The parameter copies the AMI into every region by itself
= A name search can return an untested image; a promoted pointer cannot.
? A new base image was published. When do running API servers get the patch?
+ After the app image is rebuilt and instances are replaced
- Immediately, because instances track their source AMI
- At their next reboot, when the new AMI is attached
- When the old base AMI is deregistered by cleanup
= Instances are copies taken at launch and do not change afterwards.
? The data source finds nothing in the application team's account, though the image is shared and tagged by the platform team. Why?
+ Tags set in the owner account are not visible to other accounts
- Shared AMIs can never be used as a Packer source image
- Data sources only read images created in the last day
- The manifest post-processor hides images from other accounts
= Filter on name and owner ID, or share the approved ID through a parameter.
? What does the manifest post-processor give the pipeline?
+ A JSON record of what each build produced, including artifact IDs
- A rollback of the AMI if a later provisioner happens to fail
- A vulnerability scan report of the finished image
- A lock that stops two builds from running together
= It is the machine-readable handover to later steps.
? What must a cleanup job check before deregistering an old AMI?
+ That no launch template or running workload still references it
- That its name is shorter than the newest image name
- That its build finished in under ten minutes
- That the vendor base image was also deregistered
= Scale-out from a launch template fails if its AMI is gone.

@@ packer-images-zero-hero-m05-testing-and-validation
summary: Catch bad images in three places: before the build, inside it, and by booting the finished AMI.
minutes: 40
== overview
A successful `packer build` only proves that commands exited zero. The service may be disabled at boot, a port may be closed, or cleanup may have removed something the machine needs to start. If the image is wrong, every instance launched from it is wrong at once.

Testing an image has layers. Static checks look at the template without spending money. In-build checks inspect the configured guest before capture. Boot tests launch the registered AMI as a consumer would, which is the only way to catch problems that appear on a fresh boot.

Do not try to reproduce your whole application test suite here. Image tests answer a narrower question: does this machine start correctly with the software and settings the image promises?
== how
`packer fmt -check` and `packer validate` work on the template. `validate` does not run provisioners and, unless you pass `-evaluate-datasources`, does not query data sources, so a filter that matches nothing still validates.

An in-build test is just another provisioner near the end of the `build` block. Its exit status gates the image: non-zero means Packer cleans up and registers nothing. Tools such as goss read a YAML list of expected packages, services, ports and files and exit non-zero on any mismatch. Plain shell with `set -e` works for a handful of checks.

Because the builder has already booted and been modified, in-build tests cannot see first-boot behaviour. A separate pipeline stage launches the new AMI, waits for status checks, runs the same assertions through Systems Manager or SSH, and terminates it.

| Layer | Catches | Cost |
|---|---|---|
| fmt and validate | Syntax, unknown fields, bad variables | None |
| In-build assertions | Missing packages, broken config | Part of the build |
| Boot test | Services not starting, network, cloud-init | An extra short-lived instance |

> [!GOTCHA] Delete test tools and test files before capture, but run the deletion after the assertions. A cleanup step placed first can make tests fail, or worse, a later test step can put files back into the image.
== diagram layers | Gates an image has to pass
Static :: format and validate on every commit
In-build :: assertions run before capture
Boot test :: a fresh instance from the new AMI
Promotion :: only images with passing results are tagged
== walkthrough
A small goss file, the provisioners that run it during the build, and the boot test commands run afterwards.
== example Assertions as a goss file
```yaml
package:
  nginx:
    installed: true
service:
  nginx:
    enabled: true
    running: true
port:
  tcp:80:
    listening: true
file:
  /etc/nginx/nginx.conf:
    exists: true
    mode: "0644"
```
== example Run it as the last gate in the build
The goss binary is assumed to be fetched and verified by an earlier step into `/tmp/goss`.
```hcl
provisioner "file" {
  source      = "tests/goss.yaml"
  destination = "/tmp/goss.yaml"
}

provisioner "shell" {
  inline = [
    "sudo /tmp/goss -g /tmp/goss.yaml validate",
    "sudo rm -f /tmp/goss /tmp/goss.yaml",
  ]
}
```
```output
==> amazon-ebs.web: ........
==> amazon-ebs.web: Total Duration: 0.051s
==> amazon-ebs.web: Count: 8, Failed: 0, Skipped: 0
```
== example Boot the finished AMI and check it
```bash
$ aws ec2 run-instances --image-id ami-0ddd5555ddd5555dd --instance-type t3.micro --subnet-id subnet-0123abcd --iam-instance-profile Name=ssm-test --query 'Instances[0].InstanceId' --output text
i-0fff6666fff6666ff
$ aws ec2 wait instance-status-ok --instance-ids i-0fff6666fff6666ff
$ aws ssm send-command --instance-ids i-0fff6666fff6666ff --document-name AWS-RunShellScript --parameters commands='systemctl is-active nginx' --query Command.CommandId --output text
7c1d2e3f-1111-2222-3333-444455556666
```
== fail Build passes but the service is down on new instances
cause: The install step started the service manually during the build without enabling it, so nothing starts it on the next boot.
fix: Run `systemctl enable` for the unit and assert `enabled` as well as `running`, then add the boot test.
check: systemctl is-enabled nginx
```output
disabled
```
== fail validate succeeds and build fails at once on a data source
cause: `packer validate` does not evaluate data sources by default, so an empty AMI query is found only at build time.
fix: Add `-evaluate-datasources` to the validation stage and give that stage read-only cloud credentials.
check: packer validate -evaluate-datasources .
```output
Error: Datasource.Execute failed: No AMI was found matching filters: ...
```
== fail In-build test is red but an AMI was still published
cause: The test ran in `shell-local` with its exit status swallowed, or was run after the build as a step whose result nothing checked.
fix: Keep the assertion as a guest provisioner without `|| true`, and make promotion depend on the test stage result.
check: grep -n "|| true" *.pkr.hcl scripts/*.sh
```output
scripts/test.sh:4:goss -g /tmp/goss.yaml validate || true
```
== practice
Write assertions for your image covering one package, one enabled service and one listening port. Run a build where they pass, then disable the service in an earlier step. The exercise is complete when the second build ends with a non-zero exit status, `aws ec2 describe-images --owners self` shows no new AMI, and no builder instance is left running.
== real
In-build checks are cheap and run everywhere; boot tests are what find real incidents, such as a full disk after first-boot log growth or an agent that cannot register because its identity was baked in. Teams keep assertions next to the template and grow them after each image-related incident. Flaky boot tests are the main threat: wait on a definite condition such as status checks and `cloud-init status --wait`, not on a fixed sleep.
== takeaways
- Exit status is the gate: a failing provisioner means no image.
- `validate` does not prove that lookups or scripts work.
- Test `enabled` and `running` separately; only one survives a reboot.
- A boot test from the registered AMI finds what the builder cannot.

> [!TIP] Run the identical goss file in the build and in the boot test. A difference between the two results points straight at first-boot behaviour.
== quiz
? What can a boot test find that an in-build test cannot?
+ Problems that appear only when a fresh instance starts from the AMI
- Syntax errors in the HCL template before any instance launches
- Missing required plugins on the machine running Packer
- A variable that fails its validation condition
= The builder has already been running and modified; a new boot is different.
? A provisioner's test command exits 1. What does Packer do by default?
+ Cleans up temporary resources and registers no image
- Registers the image and adds a failed tag to it
- Retries the whole build three times and then continues
- Leaves the instance running until someone approves
= Non-zero exit fails the build.
? Why can `packer validate` pass while the base AMI filter matches nothing?
+ Data sources are not evaluated unless you ask for it
- Validate only checks files ending in `.pkrvars.hcl`
- An empty result is replaced with the newest public AMI
- Filters are validated by AWS after the image is made
= Use -evaluate-datasources when you want that checked.
? The image has nginx installed and running at capture, yet new instances have it stopped. Likely cause?
+ The unit was started but never enabled for boot
- The package was removed by the AMI registration
- The security group of the builder was deleted
- The manifest file was not uploaded to the guest
= Running state is not carried across a new boot; enablement is.
? Where should removal of the test tool happen?
+ After the assertions, before the image is captured
- Before the assertions, so the image stays small
- On each instance at first boot using user data
- In a post-processor after the AMI is registered
= It must still exist while testing and must not be captured.

@@ packer-images-zero-hero-m06-secrets-and-variables
summary: Feed credentials and settings into builds without leaving them in Git, logs or the finished image.
minutes: 35
== overview
Builds often need something secret: a token for a private package repository, a licence key, cloud credentials. Each has three places to leak into: the repository, the build log and the image itself. The image is the worst, because it is copied, shared and kept for years, and anyone who can launch it can read its disk.

Packer offers typed variables, sensitive marking, variable files, environment variables and lookups into secret stores. Used together, the secret exists only for the minutes it is needed.

The strongest choice is to need no secret at all: give the builder an instance profile that can read the package bucket, or let CI obtain short-lived cloud credentials. Do not pass a long-lived password into a build just because a variable makes it easy.
== how
Values are resolved in increasing priority: the variable's `default`, then `PKR_VAR_name` environment variables, then `*.auto.pkrvars.hcl` files in the directory, then `-var` and `-var-file` flags, where later ones win.

`sensitive = true` on a variable or `local` makes Packer replace the value with `<sensitive>` in its own output. It does not encrypt anything, and it cannot stop a program on the guest from transforming and printing the value.

Secrets can be read at build time from AWS Secrets Manager with the `amazon-secretsmanager` data source, or from HashiCorp Vault with the `vault` function. Inside provisioners, `environment_vars` hands them to one script for its lifetime.

| Method | Secret lives in | Main risk |
|---|---|---|
| Default in template | Git history | Permanent exposure |
| `-var` on the command line | Shell history, process list | Visible to other users |
| `PKR_VAR_` from CI secret store | Job environment | Printed by a careless script |
| Secrets manager lookup | The store, fetched per build | Builder role too broad |

> [!GOTCHA] Deleting a secret file in a later provisioner removes the file, not necessarily its traces: shell history, apt source files containing `https://user:token@...`, and tool caches often keep a copy inside the captured disk.
== diagram flow | Path of a repository token
Secret store :: holds the value and audits access
Packer process :: reads it into a sensitive local
Provisioner env :: exposed to one script on the guest
Cleanup :: config that embedded it is removed
AMI :: contains packages but not the token
== walkthrough
Declare the variable without a default, supply it from the environment, and read another from Secrets Manager.
== example Sensitive values handled in one build
```hcl
variable "repo_token" {
  type      = string
  sensitive = true
}

data "amazon-secretsmanager" "license" {
  name   = "build/agent"
  key    = "license_key"
  region = "us-east-1"
}

local "license" {
  expression = data.amazon-secretsmanager.license.value
  sensitive  = true
}

build {
  sources = ["source.amazon-ebs.web"]

  provisioner "shell" {
    environment_vars = [
      "REPO_TOKEN=${var.repo_token}",
      "LICENSE_KEY=${local.license}",
    ]
    script = "scripts/install-agent.sh"
  }
}
```
== example A script that uses the token and leaves no copy
The credential file is readable only by root and removed even if installation fails.
```bash
$ cat scripts/install-agent.sh
#!/bin/sh
set -eu
trap 'sudo rm -f /etc/apt/auth.conf.d/private.conf' EXIT
printf 'machine repo.example.com login ci password %s\n' "$REPO_TOKEN" |
  sudo install -m 0600 /dev/stdin /etc/apt/auth.conf.d/private.conf
sudo apt-get update
sudo apt-get install -y example-agent
```
== example Supply the value without typing it on a command line
```bash
$ export PKR_VAR_repo_token="$(cat /run/secrets/repo_token)"
$ packer console .
> var.repo_token
> <sensitive>
```
== fail "Unset variable" for repo_token in CI
cause: The variable has no default and the job did not export `PKR_VAR_repo_token`, often because the CI secret is not available to pull requests from forks or to that environment.
fix: Export the variable from the CI secret store in the step that runs Packer, and do not add a fake default to silence the error.
check: env | grep -c '^PKR_VAR_repo_token='
```output
0
```
== fail A token appears in clear text in the build log
cause: A script ran with `set -x`, or the tool echoed a URL containing the credential in a form Packer's masking does not match, for example URL-encoded.
fix: Remove tracing around secret use, pass credentials through files with mode 0600 instead of URLs, and rotate the exposed token immediately.
check: grep -n "set -x" scripts/*.sh
```output
scripts/install-agent.sh:2:set -x
```
== fail AccessDeniedException from the secretsmanager data source
cause: The identity running Packer, not the builder instance, performs data source calls, and it lacks `secretsmanager:GetSecretValue` on that secret.
fix: Grant that action on the specific secret ARN, plus `kms:Decrypt` if it uses a customer managed key.
check: aws secretsmanager get-secret-value --secret-id build/agent --query Name
```output
An error occurred (AccessDeniedException) when calling the GetSecretValue operation: ...
```
== practice
Add a sensitive variable and a provisioner that writes it to a temporary root-only file, then removes it. After the build, launch the AMI and run `sudo grep -r "<your test value>" /etc /home /root /var/log /tmp`. The task passes when grep finds nothing and the build log shows no copy of the value. Use a throwaway string, not a real credential.
== real
Mature pipelines avoid stored cloud keys entirely: CI assumes a role through OpenID Connect, and the builder instance profile reads private artifacts from S3. Secret scanning runs over the repository and over a mounted copy of the image before promotion. The recurring failure is a helpful debugging line added months later that dumps the environment into the log, so review scripts that touch secrets as carefully as application code.
== takeaways
- No default for a secret variable, ever.
- `sensitive` masks Packer output; it is not encryption and not a guarantee.
- Data sources use the caller's permissions, provisioners use the guest's.
- Assume anything written to the builder disk can be read from the AMI.

> [!TIP] After any leak, rotate first and investigate second. Deleting a log or AMI does not tell you who already copied the value.
== quiz
? A variable has a default, `PKR_VAR_` is set, and `-var` is passed. Which wins?
+ The `-var` flag on the command line
- The default written in the variable block
- The `PKR_VAR_` environment variable
- Packer stops because the values conflict
= Command line values have the highest priority.
? What does `sensitive = true` actually do?
+ Hides the value in Packer's own output
- Encrypts the value inside the finished AMI
- Deletes the value from the guest after the build
- Stores the value in AWS Secrets Manager
= It is log masking only.
? A token was written to a file and deleted two steps later. What can still hold it?
+ Histories, caches or config files created while it was used
- The HCL plugin cache on the consumer's instance
- The security group rules of the temporary builder
- The AMI name generated from the timestamp
= Tools often copy credentials into their own files.
? Which identity calls Secrets Manager for a Packer data source?
+ The one running the `packer` command
- The builder instance profile
- The default user inside the guest
- The account that published the base AMI
= Data sources run on the Packer host.
? What is the best fix for a build that needs to read a private S3 bucket?
+ Attach a narrow instance profile to the builder
- Put access keys in a `.auto.pkrvars.hcl` file in Git
- Make the bucket publicly readable during builds
- Bake a long-lived key into the base image
= Temporary role credentials leave nothing behind in the image.

@@ packer-images-zero-hero-m07-ci-cd-integration
summary: Run Packer in a pipeline with short-lived credentials, cheap checks on pull requests and builds on merge.
minutes: 40
== overview
Images built from laptops carry whatever credentials, plugin versions and uncommitted files that laptop had. Moving builds into CI makes each image traceable to a commit and a run, built the same way every time.

A good pipeline separates cheap checks from expensive builds. Pull requests get formatting and validation in under a minute. Merges to the main branch and a schedule produce real images, because scheduled rebuilds are how new operating system patches arrive when no code changed.

Do not build an AMI for every pull request commit by default: it is slow, costs money and fills the account with images nobody will use. Build previews only when a change to provisioning needs proof, and expire them.
== how
The job runs `packer init`, then `fmt -check`, `validate` and, on the protected branch, `build`. Exit status is the contract: any non-zero step fails the job.

Credentials should be temporary. With GitHub Actions, the job requests an OIDC token and AWS STS exchanges it for a role session; the role's trust policy limits which repository and branch may assume it. The session must outlive the whole build, including region copies, or the final API calls fail.

The job passes build identity into the template as variables (commit SHA, run number), which become AMI name parts and tags. The manifest file is uploaded as a job artifact for later stages.

| Trigger | Stages | Result |
|---|---|---|
| Pull request | init, fmt -check, validate | Feedback only |
| Merge to main | all plus build and test | Candidate image |
| Weekly schedule | build and test | Patched candidate |
| Manual approval | publish | Image marked for use |

> [!GOTCHA] Cancelling a CI job may kill Packer before it cleans up. A graceful interrupt gives it a chance to terminate the builder; a hard kill or a lost runner does not.
== diagram flow | Stages of an image pipeline
Check :: init, format and validate
Build :: assume role and run packer build
Test :: boot the candidate AMI
Publish :: approval writes the stable pointer
== walkthrough
The workflow below runs checks everywhere and builds only on main. The shell commands show the checks as a developer runs them locally.
== example GitHub Actions workflow
```yaml
name: image
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: "0 3 * * 1"
permissions:
  id-token: write
  contents: read
concurrency:
  group: image-${{ github.ref }}
  cancel-in-progress: false
jobs:
  packer:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-packer@v3
        with:
          version: latest
      - run: packer init .
      - run: packer fmt -check -recursive .
      - run: packer validate .
      - uses: aws-actions/configure-aws-credentials@v4
        if: github.ref == 'refs/heads/main'
        with:
          role-to-assume: arn:aws:iam::111122223333:role/packer-build
          aws-region: us-east-1
      - run: packer build -color=false -timestamp-ui -var "git_sha=${GITHUB_SHA}" .
        if: github.ref == 'refs/heads/main'
      - uses: actions/upload-artifact@v4
        if: github.ref == 'refs/heads/main'
        with:
          name: packer-manifest
          path: manifest.json
```
In real use pin the Packer version and the actions.
== example The check stage run locally
`fmt -check` lists files that need formatting and exits non-zero without changing them.
```bash
$ packer fmt -check -recursive .
web.pkr.hcl
$ echo $?
3
$ packer fmt web.pkr.hcl
web.pkr.hcl
```
== fail "no valid credential sources" or AssumeRoleWithWebIdentity is not authorised
cause: The job lacks `id-token: write`, or the role trust policy does not match the repository, branch or environment in the token subject.
fix: Add the permission and compare the trust policy condition on `token.actions.githubusercontent.com:sub` with the actual ref.
check: aws sts get-caller-identity
```output
Unable to locate credentials. You can configure credentials by running "aws configure".
```
== fail packer init is rate limited on shared runners
cause: Plugin releases are fetched from GitHub and anonymous API requests from shared addresses hit the limit.
fix: Set `PACKER_GITHUB_API_TOKEN` for the init step and cache the plugin directory between runs.
check: curl -s https://api.github.com/rate_limit
```output
{"resources":{"core":{"limit":60,"remaining":0,"reset":1798549200,"used":60}, ...
```
== fail Build ends with "RequestExpired" or an expired token after a long provision
cause: The role session is shorter than the build, so cleanup and AMI calls are rejected, which can also leave resources behind.
fix: Raise `role-duration-seconds` within the role's maximum session duration and shorten the build.
check: aws iam get-role --role-name packer-build --query Role.MaxSessionDuration
```output
3600
```
== practice
Add the workflow to a sandbox repository and open a pull request containing a badly indented template. It passes the task when the pull request run fails at `fmt -check` without requesting cloud credentials, and after formatting and merging, the main run uploads a manifest naming an AMI whose tag holds the merge commit SHA.
== real
Teams usually add three things after the first version: a scheduled sweeper for leaked builder instances, a failure notification for the weekly rebuild (a silently broken schedule means months without patches), and a dedicated build account and subnet so the pipeline role cannot touch production. Self-hosted runners inside the VPC remove the need for public IPs but become infrastructure that needs its own patching.
== takeaways
- Check on pull requests, build on merge and on a schedule.
- Use OIDC role sessions, not stored access keys.
- Tag each AMI with the commit and run that made it.
- Plan for killed jobs: cleanup is not guaranteed.

> [!TIP] Keep `cancel-in-progress` off for image builds. A newer commit can wait; an interrupted builder may be left running.
== quiz
? Why run a scheduled rebuild when the repository has not changed?
+ Upstream packages and base images receive patches over time
- Packer templates expire seven days after the last commit
- AMIs stop launching unless they are rebuilt each week
- CI runners delete plugins that are not used weekly
= The inputs change even when your code does not.
? Which setting is needed for a GitHub job to request an OIDC token?
+ `id-token: write` in permissions
- `contents: write` in permissions
- `cancel-in-progress: true`
- A `PKR_VAR_oidc` variable
= Without it no token is issued for STS to exchange.
? `packer fmt -check` exits non-zero in CI. What happened to the files?
+ Nothing; it only reported that they need formatting
- They were reformatted and committed to the branch
- They were deleted because they were invalid HCL
- They were validated against AWS and rejected
= Check mode never rewrites.
? A build fails at the last step with expired credentials. What is the likely cause?
+ The role session was shorter than the total build time
- The manifest post-processor revoked the session
- The AMI name was longer than the allowed limit
- The pull request was from a branch without tests
= Long provisioning and copies can outlast the session.
? What can happen if a runner dies in the middle of a build?
+ The temporary instance and security group may remain
- Packer on AWS finishes the build without the runner
- The source AMI is deregistered as a safety measure
- The AMI is registered with only half of its files
= Cleanup runs inside the Packer process, which is gone.

@@ packer-images-zero-hero-m08-versioning-and-promotion
summary: Give every image a traceable version and move the same artifact through channels instead of rebuilding per environment.
minutes: 40
== overview
"Which image is production running, what is in it, and what do we go back to?" Versioning answers the first two; promotion answers the third. A version is an immutable identity for one build. A channel (dev, staging, prod) is a movable pointer to a version.

The principle is build once, promote the same artifact. Rebuilding for production from the same commit can still install newer packages, so what was tested is not what ships.

A small team with one environment can manage with versioned names and tags. Channel tooling earns its keep when several teams and accounts consume images and you need revocation and an audit of who uses what. Both rest on the same discipline: once a version is published, nobody changes what it contains.
== how
The version can come from a release tag or build number passed as a variable. It goes into `ami_name`, which must be unique per owner and region, and into tags along with the commit.

Promotion without extra services uses SSM parameters, one per channel. Promoting copies the value from one parameter to the next; rollback writes the previous value, which Parameter Store keeps in its history.

HCP Packer is HashiCorp's hosted registry. An `hcp_packer_registry` block in the build records each run as a version in a named bucket, with its artifacts per platform and region. Channels point to versions. Consumers read them with the `hcp-packer-version` and `hcp-packer-artifact` data sources, and a revoked version makes the lookup fail.

| Concept | SSM approach | HCP Packer |
|---|---|---|
| Version | AMI name and tags | Version in a bucket |
| Channel | Parameter per environment | Channel |
| Rollback | Write the old value | Reassign the channel |
| Block a bad image | Deprecate, deregister | Revoke the version |

> [!GOTCHA] AMI deprecation only hides an image from general listings. Anything that already has the ID can still launch it. To stop use you must change pointers, then disable or deregister the image.
== diagram flow | One artifact, several channels
Build :: version 2026.12.3 registered once
Dev channel :: points at it after tests pass
Staging channel :: same ID after integration checks
Prod channel :: same ID after approval
Previous :: stays available for rollback
== walkthrough
The template records the version, the CLI promotes it, and history gives the rollback value.
== example Versioned build recorded in HCP Packer
`HCP_CLIENT_ID` and `HCP_CLIENT_SECRET` must be set in the environment.
```hcl
variable "version" {
  type = string
}

source "amazon-ebs" "web" {
  region        = "us-east-1"
  instance_type = "t3.micro"
  ssh_username  = "ubuntu"
  source_ami    = "ami-0aaaabbbbccccdddd"
  ami_name      = "web-${var.version}"
  tags = {
    version = var.version
  }
}

build {
  hcp_packer_registry {
    bucket_name = "web-base"
    description = "Hardened web base image"
    build_labels = {
      version = var.version
    }
  }
  sources = ["source.amazon-ebs.web"]
}
```
== example Promote by copying the pointer
```bash
$ NEW=$(aws ssm get-parameter --name /images/web/staging --query Parameter.Value --output text)
$ aws ssm put-parameter --name /images/web/prod --type String --data-type aws:ec2:image --value "$NEW" --overwrite
{
    "Version": 12,
    "Tier": "Standard"
}
```
== example Find the value to roll back to
```bash
$ aws ssm get-parameter-history --name /images/web/prod --query 'Parameters[-2:].[Version,Value]' --output text
11	ami-0aaaa1111aaaa1111
12	ami-0bbbb2222bbbb2222
```
== fail "AMI Name: 'web-2026.12.3' is used by an existing AMI"
cause: The same version was built before. AMI names are unique per account and region, and Packer checks before launching.
fix: Increase the version. Use `-force` only on throwaway images, because it deregisters the existing AMI that others may be using.
check: aws ec2 describe-images --owners self --filters Name=name,Values=web-2026.12.3 --query 'Images[].ImageId' --output text
```output
ami-0aaaa1111aaaa1111
```
== fail Production differs from what staging tested
cause: The pipeline ran `packer build` again for production, so package versions and possibly the base AMI differ.
fix: Remove the production build. Promote the staging AMI ID and share or copy it to the production account and region.
check: aws ec2 describe-images --image-ids ami-0aaaa1111aaaa1111 ami-0bbbb2222bbbb2222 --query 'Images[].[ImageId,CreationDate]' --output text
```output
ami-0aaaa1111aaaa1111	2026-12-01T03:10:11.000Z
ami-0bbbb2222bbbb2222	2026-12-08T09:42:57.000Z
```
== fail Rollback points at an AMI that no longer launches
cause: Retention cleanup deregistered the previous version, and only the pointer history remembered it.
fix: Keep at least the last few promoted versions per channel out of cleanup by tagging them, and check the target before writing the pointer.
check: aws ec2 describe-images --image-ids ami-0aaaa1111aaaa1111
```output
An error occurred (InvalidAMIID.NotFound) when calling the DescribeImages operation: The image id '[ami-0aaaa1111aaaa1111]' does not exist
```
== practice
Build two versions, point a `prod` parameter at the first, then the second, then roll back using only the parameter history. You succeed when `get-parameter` returns the first AMI ID, an instance launched with `resolve:ssm:` of that parameter reports the first version tag, and no new build ran during rollback.
== real
The pointer model works well until consumers cache it: a launch template using a resolved parameter picks up the change at the next launch, while code that looked the ID up at deploy time keeps the old one until redeployed. Document which your services do. Teams also record promotion events (who, which version, which tests) because "who moved prod" is the first question during an incident.
== takeaways
- Versions are immutable, channels move.
- Promote an ID; never rebuild for a later environment.
- Rollback is only real if the old image still exists.
- Deprecation hides, it does not block.

> [!TIP] Put the version in a file inside the image too, such as `/etc/image-version`, so an engineer on a server can identify it without cloud API access.
== quiz
? Why is building again for production from the same commit risky?
+ Packages or the base image may have changed since staging
- AWS rejects two builds from one Git commit in a month
- Packer adds production settings to every second build
- The second build cannot use the same instance type
= Same source code does not mean same bits.
? What is a channel in image promotion?
+ A movable pointer to one specific version
- A copy of the image made for each region
- A network path used by the build instance
- A plugin that downloads provisioner scripts
= Promotion changes the pointer, not the artifact.
? A deprecated AMI is still launched by an Auto Scaling group. Is that expected?
+ Yes, holders of the ID can still launch a deprecated AMI
- No, deprecation removes the snapshots behind the image
- No, deprecation blocks launches in every account
- Yes, but only for instances that are already stopped
= Deprecation affects discovery, not the ability to launch by ID.
? What does `-force` do when the AMI name already exists?
+ Removes the existing AMI so the new one can use the name
- Appends a number to the new name and keeps both images
- Updates the existing AMI's disk contents in place
- Skips the build and reports the existing AMI as output
= That is why it is dangerous for published images.
? A consumer used a revoked HCP Packer version through the version data source. What happens?
+ The lookup fails and the build stops
- A warning is printed and the build continues
- The newest version is silently substituted
- The running servers are terminated at once
= Revocation is enforced at lookup time.

@@ packer-images-zero-hero-m09-security-hardening
summary: Ship images that are hardened, scrubbed of identity and encrypted, and prove it with a scan.
minutes: 45
== overview
An image is the cheapest place to apply security settings: do it once and every instance starts compliant. It is also the easiest place to spread a mistake, such as a shared SSH host key, a leftover authorised key or an unencrypted snapshot.

Hardening here means three things. Reduce what is on the machine and tighten how it is configured. Remove everything that identifies the build machine. Protect the artifact itself with encryption and restricted sharing.

Do not apply a benchmark blindly. Some CIS items disable things your workload needs, such as IP forwarding on a Kubernetes node. Choose a profile, record each exception with a reason, and test the result. Each of the three needs its own check, because a passing benchmark says nothing about leftover keys or an unencrypted snapshot.
== how
Hardening steps are ordinary provisioners: package removal, sshd and sysctl settings, audit rules, file permissions. A scanner such as OpenSCAP or Lynis then evaluates the live guest and writes a report, which the `file` provisioner can download with `direction = "download"`.

Identity cleanup comes last. SSH host keys and `/etc/machine-id` are generated per machine; if captured, every instance shares them. `cloud-init clean` resets first-boot state so user data and key injection run again.

On the artifact side, `encrypt_boot` produces encrypted snapshots, `imds_support = "v2.0"` registers the AMI so instances from it require token-based metadata by default, and `metadata_options` applies the same requirement to the builder itself.

| Item | Why it matters | Where to set it |
|---|---|---|
| Disable password SSH | Stops password guessing | sshd drop-in |
| Remove host keys | Avoids shared identity | cleanup step |
| Encrypt snapshots | Protects data at rest | `encrypt_boot` |
| Require IMDSv2 | Limits credential theft through SSRF | `imds_support` |

> [!GOTCHA] An AMI encrypted with the AWS managed `aws/ebs` key cannot be shared with another account. Use a customer managed key and grant the consuming account use of it.
== diagram layers | What protects an instance from this image
Minimal packages :: fewer services and fewer CVEs
OS settings :: sshd, sysctl, audit and permissions
Clean identity :: unique keys and machine ID per boot
Artifact controls :: encryption and restricted sharing
Evidence :: scan report kept with the version
== walkthrough
The source settings protect the artifact, the script hardens and scrubs the guest, and a command verifies the result on a new instance.
== example Artifact protections on the source
```hcl
source "amazon-ebs" "hardened" {
  region        = "us-east-1"
  instance_type = "t3.micro"
  ssh_username  = "ubuntu"
  source_ami    = "ami-0aaaabbbbccccdddd"
  ami_name      = "hardened-{{timestamp}}"

  encrypt_boot = true
  kms_key_id   = "alias/ami"
  imds_support = "v2.0"

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
}
```
== example Harden, then scrub, in this order
Run the script as root through the sudo `execute_command`, as the final provisioner.
```bash
$ cat scripts/harden.sh
#!/bin/sh
set -eu
printf 'PasswordAuthentication no\nPermitRootLogin no\nX11Forwarding no\n' > /etc/ssh/sshd_config.d/00-hardening.conf
sshd -t
apt-get purge -y telnet ftp || true
apt-get -y upgrade
apt-get clean
rm -f /etc/ssh/ssh_host_*
cloud-init clean --logs
truncate -s 0 /etc/machine-id
rm -f /root/.ssh/authorized_keys /home/ubuntu/.ssh/authorized_keys /home/ubuntu/.bash_history
```
The file is prefixed `00-` because sshd keeps the first value it reads for each option.
== example Verify on an instance launched from the AMI
```bash
$ sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'
permitrootlogin no
passwordauthentication no
$ aws ec2 describe-images --image-ids ami-0eee7777eee7777ee --query 'Images[].[ImdsSupport,BlockDeviceMappings[0].Ebs.Encrypted]' --output text
v2.0	True
```
== fail Hardening file is in place but password login is still accepted
cause: Another file in `sshd_config.d` that sorts earlier, often written by cloud-init, sets `PasswordAuthentication yes`, and the first occurrence wins.
fix: Name your drop-in so it sorts first and assert the effective value with `sshd -T`, not by reading your own file.
check: grep -r PasswordAuthentication /etc/ssh/sshd_config.d/
```output
/etc/ssh/sshd_config.d/00-hardening.conf:PasswordAuthentication no
/etc/ssh/sshd_config.d/50-cloud-init.conf:PasswordAuthentication yes
```
== fail Every instance presents the same SSH host key
cause: The host keys generated on the builder were captured in the image.
fix: Delete `/etc/ssh/ssh_host_*` as a late step and reset cloud-init so new keys are generated at first boot.
check: ssh-keyscan -t ed25519 10.0.1.10 10.0.1.11
```output
10.0.1.10 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSameKey
10.0.1.11 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSameKey
```
== fail Consumer account cannot launch the shared encrypted AMI
cause: The AMI was shared but the KMS key policy does not let that account use the key, or the image uses the AWS managed key.
fix: Encrypt with a customer managed key and allow the consumer account to use and create grants on it, in the key policy and in the consumer's IAM policy.
check: aws kms get-key-policy --key-id 1234abcd-12ab-34cd-56ef-1234567890ab --policy-name default --output text
```output
(no statement naming the consumer account)
```
== practice
Add the cleanup script to your build and launch two instances from the result. Confirm that `cat /etc/machine-id` and the ed25519 host key fingerprint differ between them, that `sshd -T` reports password authentication off, and that you can still log in with the launch key pair.
== real
Hardened images fail most often in the cleanup stage, not the hardening stage: an over-eager script removes something needed at boot and the boot test is the only thing that notices. Keep scan reports with the image version so an auditor can be answered months later. Block public AMI sharing at the account level (`aws ec2 enable-image-block-public-access`) so one wrong `ami_groups` value cannot publish a disk to the world.
== takeaways
- Order matters: harden, scan, then remove identity.
- Verify effective settings, not the files you wrote.
- Shared encrypted images need a customer managed key.
- Rescan published images; new CVEs appear after build day.

> [!TIP] Keep benchmark exceptions in the repository next to the profile, each with an owner and a reason, so a scan failure is either new or explained.
== quiz
? Why delete SSH host keys before capture?
+ Otherwise all instances share one identity that can be impersonated
- Otherwise Packer cannot terminate the temporary builder instance
- Otherwise the AMI name collides with the previous build
- Otherwise encrypted snapshots cannot be copied to a region
= Each machine should generate its own keys.
? What does `imds_support = "v2.0"` do?
+ Makes instances from the AMI require metadata tokens by default
- Encrypts the instance metadata stored in the snapshot
- Removes the metadata service from the build instance
- Restricts the AMI to a second version of Packer
= It is recorded on the AMI and applies at launch.
? Your sshd drop-in says no passwords but `sshd -T` says yes. Why?
+ An earlier-sorting file set the option first
- sshd ignores all files in the drop-in directory
- The AMI registration rewrote the sshd settings
- Packer restores the original file before capture
= sshd uses the first value found for each keyword.
? Which key choice allows sharing an encrypted AMI across accounts?
+ A customer managed KMS key with access granted to them
- The AWS managed `aws/ebs` key in the build account
- Any SSH key pair imported into the consumer account
- No key, because encryption is removed when sharing
= AWS managed keys cannot be shared.
? Where should the identity cleanup run?
+ After hardening and testing, just before capture
- First, so later steps run on a clean machine
- On the Packer host after the build finishes
- On each instance one day after it launches
= Later steps could regenerate the identity data.

@@ packer-images-zero-hero-m10-enterprise-image-factories
summary: Run image building as a shared service with ownership, distribution, retention and fleet exposure tracking.
minutes: 45
== overview
An image factory is the organisation-wide version of a golden pipeline: many image families, several operating systems, dozens of consuming accounts and a security team that wants proof. The product is not an AMI but a supply of current, approved images with a clear contract.

It solves duplicated effort and unknown exposure. When a critical vulnerability lands, one team can say which images contain it, publish fixed ones and list the fleets still on old versions.

It is not worth it for a handful of services. A factory adds a platform team, review gates and lead time. If teams must wait weeks for a package, they will fork around you and the control is lost.
== how
The factory has a dedicated build account. A template library holds one base per operating system, with shared provisioning modules. Each build passes tests and scans, then distribution makes it available: share with `ami_org_arns` or `ami_ou_arns` and the KMS key, or copy where an account must own its image.

Consumers follow a published contract: a parameter or channel name per family, a support window and a deprecation date set with `deprecate_at`. Governance on the consumer side can restrict which image owners may be launched.

Exposure tracking joins two datasets: running instances with their image IDs, and the registry of which version and packages each ID holds.

| Concern | Owner | Signal to watch |
|---|---|---|
| Base images | Platform team | Age of latest approved version |
| Application images | Product teams | Age of the base they use |
| Exceptions | Security | Expiry date of each waiver |
| Retention | Platform team | Images past window still in use |

> [!GOTCHA] Deregistering an AMI does not affect running instances, so nothing alarms. The failure appears later, when an Auto Scaling group tries to scale out or replace a host and the launch is rejected.
== diagram map | Parts of an image factory | Registry
Build account :: isolated credentials and network
Template library :: reviewed bases and shared scripts
Gates :: tests, scans and approval
Distribution :: sharing, copies and channel names
Fleet inventory :: who runs which version
Retention :: deprecate, then remove unused images
== walkthrough
Share a build with an organisation, then answer the two questions a factory is asked most: what is running, and how old is it.
== example Distribute one build to the organisation
```hcl
source "amazon-ebs" "base" {
  region        = "us-east-1"
  instance_type = "t3.micro"
  ssh_username  = "ubuntu"
  source_ami    = "ami-0aaaabbbbccccdddd"
  ami_name      = "factory-ubuntu-{{timestamp}}"
  encrypt_boot  = true
  kms_key_id    = "arn:aws:kms:us-east-1:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab"
  ami_org_arns  = ["arn:aws:organizations::111122223333:organization/o-exampleorgid"]
  deprecate_at  = timeadd(timestamp(), "2160h")
}
```
== example Which images does this account run?
```bash
$ aws ec2 describe-instances --filters Name=instance-state-name,Values=running --query 'Reservations[].Instances[].ImageId' --output text | tr '\t' '\n' | sort | uniq -c
     14 ami-0aaaa1111aaaa1111
      3 ami-0bbbb2222bbbb2222
```
== example How old are those images?
```bash
$ aws ec2 describe-images --image-ids ami-0aaaa1111aaaa1111 ami-0bbbb2222bbbb2222 --query 'Images[].[ImageId,Name,CreationDate]' --output text
ami-0aaaa1111aaaa1111	factory-ubuntu-1798000000	2026-12-23T03:06:40.000Z
ami-0bbbb2222bbbb2222	factory-ubuntu-1766000000	2025-12-17T19:33:20.000Z
```
== fail Accounts can see the AMI but instance launches fail on the key
cause: Sharing the image does not grant use of its KMS key, and Auto Scaling needs its own grant through the service-linked role in the consumer account.
fix: Allow consumer accounts in the key policy and create a KMS grant for the Auto Scaling service-linked role where groups launch these images.
check: aws autoscaling describe-scaling-activities --auto-scaling-group-name api --max-items 1 --query 'Activities[].StatusMessage'
```output
[
    "Client.InternalError: Client error on launch"
]
```
== fail Scale-out stops after a retention job ran
cause: The job deregistered an image still referenced by a launch template in another account, which it did not inspect.
fix: Collect references from every consuming account before removal, deprecate first, and leave a waiting period between disabling and deregistering.
check: aws ec2 describe-images --image-ids ami-0bbbb2222bbbb2222
```output
An error occurred (InvalidAMIID.NotFound) when calling the DescribeImages operation: The image id '[ami-0bbbb2222bbbb2222]' does not exist
```
== fail Teams stop updating and pin an old version
cause: A new base changed behaviour without notice (a removed package, a stricter setting), so consumers froze it to stay safe.
fix: Publish a change list per version, offer a candidate channel before the approved one moves, and set a support window that is enforced.
check: aws ssm get-parameter --name /images/ubuntu/approved --query Parameter.Version
```output
58
```
== practice
In a sandbox, write a short script that lists running instances, resolves each image's creation date and prints instances whose image is older than 30 days. Verify it by launching one instance from a current image and one from an older one: only the older must be listed.
== real
Factories succeed when consuming is easier than not consuming: a stable parameter name, a predictable weekly release, and a fast path for an urgent package. Measure the age of images in production rather than the number of builds. At scale, KMS grants, copy quotas and region-by-region snapshot cost cause more trouble than Packer itself. Some organisations choose EC2 Image Builder for AWS-only fleets and keep Packer for multi-cloud.
== takeaways
- The contract (name, cadence, support window) matters more than the tooling.
- Sharing an encrypted image also means sharing key access.
- Retention must see references across all accounts.
- Track age of running images to see real exposure.

> [!TIP] Report "percentage of instances on an image newer than 30 days" per team. It turns patching from an argument into a number.
== quiz
? A retention job removed an AMI and nothing broke until a week later. Why the delay?
+ Running instances are unaffected; only new launches need the AMI
- AWS keeps deregistered images launchable for seven days
- Instances reread their AMI from disk once every week
- Snapshots are restored into running volumes on a timer
= The reference is used at launch time.
? What must accompany sharing an encrypted AMI with another account?
+ Permission for that account to use the KMS key
- A copy of the Packer template and its variables
- The private half of the builder's temporary key
- A new plugin installed in the consumer account
= Without the key the snapshots cannot be read.
? Which measure best shows exposure to an unpatched base?
+ Age and version of images behind running instances
- Number of successful Packer builds in the last week
- Size of the template library in lines of HCL code
- Total count of AMIs registered in the build account
= Only what is running can be attacked.
? Why do consumers tend to freeze on an old version?
+ Base changes arrived without notice and broke their services
- Packer prevents upgrades of the source AMI after first use
- Parameter Store deletes values that are read too often
- AWS requires a manual quota increase for each new image
= Predictability is what keeps people on current images.
? When is a factory probably the wrong investment?
+ A few services run by one team with simple needs
- Many accounts must prove patch levels to auditors
- Several operating systems share the same agents
- Vulnerabilities must be fixed across all fleets fast
= The overhead outweighs the benefit at small scale.
