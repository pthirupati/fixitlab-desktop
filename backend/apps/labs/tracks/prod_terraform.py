"""Terraform gaps: Terragrunt, `terraform test`, check blocks, Sentinel, OPA and depends_on.  The configuration files are
real files on the host; each command reads them and answers from what they say."""
from __future__ import annotations

import re

from .common import lab
from .kit import command, fail, install, ok, read
from .product_kit import OWN, full_hints

LIMITS = ["The terraform, terragrunt, sentinel and opa tools are modelled for the files of this lab only: they read what the files say and no "
          "provider, cloud account or state backend is contacted."]
ROOT = "/opt/tf"


def _code(state, path: str) -> str:
    """The file without comments."""
    return "\n".join(line.split("#")[0] if line.lstrip().startswith("#") else line for line in read(state, f"{ROOT}/{path}").splitlines())


def _has(state, path: str, pattern: str) -> bool:
    return re.search(pattern, _code(state, path), re.S) is not None


def _lab(slug, difficulty, title, *, ticket, symptom, goal, files, tasks, keep, fix, partial, damage, hints, learn, bins):
    def setup(state):
        install(state, slug, {"on": True}, {f"{ROOT}/{p}": t for p, t in files.items()}, bins=bins)

    OWN.add(slug)
    lab(slug, "terraform", difficulty, title, summary=goal, ticket=f"{ticket} The configuration is in {ROOT}.", symptom=symptom,
        objectives=[t for t, _ in tasks], hints=[*full_hints(hints, "the ticket and the files under /opt/tf"), f"Edit {', '.join(sorted(files))} under {ROOT} with vi, sed or a redirect, then run the command again.",
        "Commands: " + "; ".join(fix)], solution="Commands: " + "; ".join(fix), tags=["terraform", *slug.split("-")[1:3]], learn=learn, setup=setup,
        tasks=[(t, (lambda f: lambda s: (True, "") if f(s) else (False, "the files or the run do not show this yet"))(f)) for t, f in tasks],
        constraint=(keep[0], lambda s: (True, "") if keep[1](s) else (False, keep[0])), fix=fix, partial=partial, damage=damage, limits=LIMITS)


def _on(name: str, key: str):
    """Answer `name args` in the lab `key`."""
    def wrap(fn):
        command(name, key)(lambda state, data, args: fn(state, args))
        return fn
    return wrap


def _append(path: str, *lines: str) -> str:
    return "printf '%s\\n' " + " ".join(f"'{x}'" for x in lines) + f" >> {ROOT}/{path}"


# --------------------------------------------------------------------------- Terragrunt
def _tg_ok(s):
    return (_has(s, "live/terragrunt.hcl", r"key\s*=\s*\"\$\{path_relative_to_include\(\)\}/terraform\.tfstate\""),
            _has(s, "live/prod/app/terragrunt.hcl", r"dependency\s+\"vpc\"\s*\{[^}]*config_path\s*=\s*\"\.\./vpc\"")
            and _has(s, "live/prod/app/terragrunt.hcl", r"subnet_id\s*=\s*dependency\.vpc\.outputs\.subnet_id"))


@_on("terragrunt", "tf-terragrunt-state-and-dependency")
def _terragrunt(state, args):
    if "plan" not in args:
        return fail("usage: terragrunt run-all plan")
    key, dep = _tg_ok(state)
    if not key:
        return fail("Error: prod/app and prod/vpc write the same state object terraform.tfstate; each unit needs its own key")
    if not dep:
        return fail("Error: prod/app: subnet_id is a hard-coded id that does not exist; read it from the vpc unit with a dependency block")
    return ok("prod/vpc: Plan: 2 to add\nprod/app: Plan: 1 to add (subnet_id from dependency.vpc)\nRun Summary: 2 units succeeded")


_lab("tf-terragrunt-state-and-dependency", "hard", "Terragrunt Units Overwrite Each Other's State",
     ticket="INC-9901: after applying prod/app the VPC state disappeared: both units share one state key and the app hard-codes a subnet id.",
     symptom="terragrunt run-all plan errors.", goal="Each unit has its own state and the app reads the subnet from the VPC unit.",
     files={"live/terragrunt.hcl": 'remote_state {\n  backend = "s3"\n  config = {\n    bucket = "fixitlab-tfstate"\n    key    = "terraform.tfstate"\n    region = "ap-south-1"\n  }\n}\n',
            "live/prod/vpc/terragrunt.hcl": 'include "root" {\n  path = find_in_parent_folders()\n}\n',
            "live/prod/app/terragrunt.hcl": 'include "root" {\n  path = find_in_parent_folders()\n}\n\ninputs = {\n  subnet_id = "subnet-0000"\n}\n'},
     tasks=[("Each unit gets its own state key", lambda s: _tg_ok(s)[0]), ("The app depends on the vpc unit and uses its output", lambda s: _tg_ok(s)[1]), ("run-all plan succeeds", lambda s: all(_tg_ok(s)))],
     keep=("The state bucket is unchanged", lambda s: _has(s, "live/terragrunt.hcl", r"bucket\s*=\s*\"fixitlab-tfstate\"")),
     fix=[f"sed -i 's|key    = \"terraform.tfstate\"|key    = \"${{path_relative_to_include()}}/terraform.tfstate\"|' {ROOT}/live/terragrunt.hcl",
          _append("live/prod/app/terragrunt.hcl", 'dependency "vpc" {', '  config_path = "../vpc"', "}"),
          f"sed -i 's|subnet_id = \"subnet-0000\"|subnet_id = dependency.vpc.outputs.subnet_id|' {ROOT}/live/prod/app/terragrunt.hcl", "terragrunt run-all plan"],
     partial=[[_append("live/prod/app/terragrunt.hcl", 'dependency "vpc" {', '  config_path = "../vpc"', "}")]],
     damage=[[f"sed -i 's|fixitlab-tfstate|other-bucket|' {ROOT}/live/terragrunt.hcl"]],
     hints=["Run `terragrunt run-all plan` and read the error.", "`path_relative_to_include()` differs per unit.", "Add `dependency \"vpc\"` and use `dependency.vpc.outputs.subnet_id`."],
     learn=["Terragrunt remote_state", "Unit dependencies"], bins=("terragrunt",))


# --------------------------------------------------------------------------- terraform test
def _tt_results(s):
    versioned = _has(s, "module/main.tf", r"versioning_configuration\s*\{[^}]*status\s*=\s*\"Enabled\"")
    tagged = _has(s, "module/main.tf", r"owner\s*=\s*\"payments\"")
    asserts = _has(s, "module/tests/bucket.tftest.hcl", r"assert\s*\{[^}]*status\s*==\s*\"Enabled\"")
    owner_assert = _has(s, "module/tests/bucket.tftest.hcl", r"assert\s*\{[^}]*tags\[\"owner\"\]\s*==\s*\"payments\"")
    return versioned, tagged, asserts, owner_assert


@_on("terraform", "tf-test-assertions")
def _tftest(state, args):
    if args[:1] != ["test"]:
        return fail("usage: terraform test")
    versioned, tagged, asserts, owner_assert = _tt_results(state)
    failures = []
    if asserts and not versioned:
        failures.append("Error: Test assertion failed: versioning must be Enabled")
    if owner_assert and not tagged:
        failures.append("Error: Test assertion failed: owner tag must be payments")
    if failures:
        return fail("tests/bucket.tftest.hcl... fail\n" + "\n".join(failures) + "\nFailure! 0 passed, 1 failed.")
    return ok("tests/bucket.tftest.hcl... pass\nSuccess! 1 passed, 0 failed.")


_lab("tf-test-assertions", "medium", "Module Release Blocked by Its Own Tests",
     ticket="CHG-9908: `terraform test` fails for the bucket module. The platform team also requires a test that the owner tag is payments.",
     symptom="One assertion fails.", goal="The module meets its tests and the tests cover the owner tag.",
     files={"module/main.tf": 'resource "aws_s3_bucket" "this" {\n  bucket = "fixitlab-reports"\n  tags = {\n    owner = "unknown"\n  }\n}\n\nresource "aws_s3_bucket_versioning" "this" {\n  bucket = aws_s3_bucket.this.id\n  versioning_configuration {\n    status = "Suspended"\n  }\n}\n',
            "module/tests/bucket.tftest.hcl": 'run "defaults" {\n  command = plan\n\n  assert {\n    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"\n    error_message = "versioning must be Enabled"\n  }\n}\n'},
     tasks=[("The module enables versioning", lambda s: _tt_results(s)[0]), ("The test asserts the owner tag and the module satisfies it", lambda s: _tt_results(s)[1] and _tt_results(s)[3]),
            ("terraform test passes with both assertions", lambda s: all(_tt_results(s)))],
     keep=("The versioning assertion is not removed or weakened", lambda s: _tt_results(s)[2]),
     fix=[f"sed -i 's|Suspended|Enabled|' {ROOT}/module/main.tf", f"sed -i 's|owner = \"unknown\"|owner = \"payments\"|' {ROOT}/module/main.tf",
          f"sed -i '$d' {ROOT}/module/tests/bucket.tftest.hcl",
          _append("module/tests/bucket.tftest.hcl", "  assert {", '    condition     = aws_s3_bucket.this.tags["owner"] == "payments"', '    error_message = "owner tag must be payments"', "  }", "}"),
          "terraform test"],
     partial=[[f"sed -i 's|Suspended|Enabled|' {ROOT}/module/main.tf"]],
     damage=[[f"sed -i 's|== \"Enabled\"|== \"Suspended\"|' {ROOT}/module/tests/bucket.tftest.hcl"]],
     hints=["`cd /opt/tf/module` is not needed: read the test file and run `terraform test`.", "Fix the module, not the test.", "Add a second assert inside the run block for `tags[\"owner\"]`."],
     learn=["terraform test", "Assertions"], bins=("terraform",))


# --------------------------------------------------------------------------- check blocks
def _check_parts(s):
    block = re.search(r"check\s+\"(\w+)\"\s*\{(.*)\}", _code(s, "site/checks.tf"), re.S)
    body = block.group(2) if block else ""
    data = re.search(r"data\s+\"http\"\s+\"\w+\"\s*\{[^}]*url\s*=\s*\"https://shop\.fixitlab\.local/healthz\"", body, re.S) is not None
    assertion = re.search(r"assert\s*\{[^}]*status_code\s*==\s*200", body, re.S) is not None
    return data, assertion


@_on("terraform", "tf-check-block-health")
def _tfcheck(state, args):
    if args[:1] != ["plan"]:
        return fail("usage: terraform plan")
    data, assertion = _check_parts(state)
    if not (data and assertion):
        return ok("No changes. Your infrastructure matches the configuration.\n(no checks are defined)")
    return ok("Warning: Check block assertion failed\n  shop health endpoint returned 503\nNo changes. Your infrastructure matches the configuration.")


_lab("tf-check-block-health", "medium", "Plan Says No Changes While the Shop Is Down",
     ticket="INC-9915: the shop returned 503 for an hour and every plan was clean. Add a `check` block that requests https://shop.fixitlab.local/healthz and warns unless it returns 200.",
     symptom="No health verification in the configuration.", goal="terraform plan warns when the health endpoint is not 200.",
     files={"site/main.tf": 'resource "aws_lb" "shop" {\n  name = "shop"\n}\n', "site/checks.tf": "# health checks go here\n"},
     tasks=[("A check block requests the health endpoint with the http data source", lambda s: _check_parts(s)[0]), ("It asserts status_code == 200", lambda s: _check_parts(s)[1]), ("terraform plan reports the failing check", lambda s: all(_check_parts(s)))],
     keep=("The load balancer resource is unchanged", lambda s: _has(s, "site/main.tf", r"resource\s+\"aws_lb\"\s+\"shop\"\s*\{\s*name\s*=\s*\"shop\"\s*\}")),
     fix=[_append("site/checks.tf", 'check "shop_health" {', '  data "http" "healthz" {', '    url = "https://shop.fixitlab.local/healthz"', "  }", "  assert {",
                  "    condition     = data.http.healthz.status_code == 200", '    error_message = "shop health endpoint is not returning 200"', "  }", "}"), "terraform plan"],
     partial=[[_append("site/checks.tf", 'check "shop_health" {', '  data "http" "healthz" {', '    url = "https://shop.fixitlab.local/healthz"', "  }", "}")]],
     damage=[[f"sed -i 's|name = \"shop\"|name = \"shop2\"|' {ROOT}/site/main.tf"]],
     hints=["A check block may hold its own data source and assert.", "The data source is `data \"http\"` with a url.", "Assert `data.http.NAME.status_code == 200`."], learn=["check blocks", "Continuous validation"], bins=("terraform",))


# --------------------------------------------------------------------------- Sentinel
def _sent(s):
    enforced = _has(s, "policy/sentinel.hcl", r"policy\s+\"no-public-buckets\"\s*\{[^}]*enforcement_level\s*=\s*\"hard-mandatory\"")
    private = _has(s, "policy/main.tf", r"acl\s*=\s*\"private\"")
    rule = _has(s, "policy/no-public-buckets.sentinel", r"acl\s+is\s+\"private\"")
    return enforced, private, rule


@_on("sentinel", "tf-sentinel-enforcement")
def _sentinel(state, args):
    if args[:1] != ["apply"]:
        return fail("usage: sentinel apply")
    enforced, private, rule = _sent(state)
    passed = private or not rule
    level = "hard-mandatory" if enforced else "advisory"
    text = f"{'PASS' if passed else 'FAIL'} - no-public-buckets.sentinel ({level})"
    if passed:
        return ok(text)
    return fail(text + "\nbucket acl must be private") if enforced else ok(text + "\nadvisory only: the run continues")


_lab("tf-sentinel-enforcement", "medium", "Public Bucket Passed the Policy Check",
     ticket="SEC-9922: a public bucket reached production because the Sentinel policy is only advisory.", symptom="sentinel apply fails but the run continues.",
     goal="The policy blocks violations and the configuration complies.",
     files={"policy/sentinel.hcl": 'policy "no-public-buckets" {\n  source            = "./no-public-buckets.sentinel"\n  enforcement_level = "advisory"\n}\n',
            "policy/no-public-buckets.sentinel": 'import "tfplan/v2" as tfplan\n\nmain = rule {\n  all tfplan.resource_changes as _, rc {\n    rc.change.after.acl is "private"\n  }\n}\n',
            "policy/main.tf": 'resource "aws_s3_bucket_acl" "reports" {\n  bucket = "fixitlab-reports"\n  acl    = "public-read"\n}\n'},
     tasks=[("The policy is hard-mandatory", lambda s: _sent(s)[0]), ("The bucket ACL is private", lambda s: _sent(s)[1]), ("sentinel apply passes under enforcement", lambda s: all(_sent(s)))],
     keep=("The policy rule itself is not weakened", lambda s: _sent(s)[2]),
     fix=[f"sed -i 's|advisory|hard-mandatory|' {ROOT}/policy/sentinel.hcl", f"sed -i 's|public-read|private|' {ROOT}/policy/main.tf", "sentinel apply"],
     partial=[[f"sed -i 's|advisory|hard-mandatory|' {ROOT}/policy/sentinel.hcl"]],
     damage=[[f"sed -i 's|acl is \"private\"|acl is not \"\"|' {ROOT}/policy/no-public-buckets.sentinel"]],
     hints=["Run `sentinel apply` and read the level.", "Advisory never blocks.", "Change the level and fix the resource, not the rule."], learn=["Sentinel enforcement levels", "Policy sets"], bins=("sentinel",))


# --------------------------------------------------------------------------- OPA
def _opa_parts(s):
    m = re.search(r"allowed\s*:?=\s*\{([^}]*)\}", _code(s, "opa/instance.rego"))
    allowed = set(re.findall(r"\"([^\"]+)\"", m.group(1))) if m else set()
    denies = _has(s, "opa/instance.rego", r"deny\b.*not\s+allowed\[")
    used = re.findall(r"instance_type\s*=\s*\"([^\"]+)\"", _code(s, "opa/main.tf"))
    return allowed, denies, used


@_on("opa", "tf-opa-instance-policy")
def _opa(state, args):
    if args[:1] != ["eval"]:
        return fail("usage: opa eval data.terraform.deny")
    allowed, denies, used = _opa_parts(state)
    bad = [t for t in used if t not in allowed]
    if not denies:
        bad = [t for t in used if t in allowed]
    return ok("[" + ", ".join(f'"instance type {t} is not allowed"' for t in bad) + "]")


_lab("tf-opa-instance-policy", "hard", "OPA Policy Rejects Approved Sizes and Allows Huge Ones",
     ticket="FIN-9929: the rego policy is inverted: it denies the approved types and lets a p4d.24xlarge through. Approved: t3.micro and m5.large only.",
     symptom="opa eval denies the wrong resources.", goal="The policy denies everything outside the approved list and the plan complies.",
     files={"opa/instance.rego": 'package terraform\n\nallowed := {"t3.micro", "m5.large", "p4d.24xlarge"}\n\ndeny contains msg if {\n  some r in input.resource_changes\n  allowed[r.change.after.instance_type]\n  msg := sprintf("instance type %s is not allowed", [r.change.after.instance_type])\n}\n',
            "opa/main.tf": 'resource "aws_instance" "api" {\n  instance_type = "m5.large"\n}\n\nresource "aws_instance" "batch" {\n  instance_type = "p4d.24xlarge"\n}\n'},
     tasks=[("The allowed set holds only the approved types", lambda s: _opa_parts(s)[0] == {"t3.micro", "m5.large"}), ("The rule denies types that are not allowed", lambda s: _opa_parts(s)[1]),
            ("The plan uses approved types only", lambda s: _opa_parts(s)[1] and bool(_opa_parts(s)[2]) and set(_opa_parts(s)[2]) <= {"t3.micro", "m5.large"} and _opa_parts(s)[0] == {"t3.micro", "m5.large"})],
     keep=("Both instances stay in the configuration", lambda s: len(_opa_parts(s)[2]) == 2),
     fix=[f"sed -i 's|, \"p4d.24xlarge\"}}|}}|' {ROOT}/opa/instance.rego", f"sed -i 's|  allowed\\[r|  not allowed[r|' {ROOT}/opa/instance.rego",
          f"sed -i 's|p4d.24xlarge|m5.large|' {ROOT}/opa/main.tf", "opa eval data.terraform.deny"],
     partial=[[f"sed -i 's|p4d.24xlarge|m5.large|' {ROOT}/opa/main.tf"]],
     damage=[[f"sed -i '/aws_instance\" \"batch\"/,$d' {ROOT}/opa/main.tf"]],
     hints=["Evaluate and compare with the approved list.", "A deny rule should match what is NOT allowed.", "Remove the GPU type from the set, negate the lookup, fix the batch instance."], learn=["Rego deny rules", "Policy as code"], bins=("opa",))


# --------------------------------------------------------------------------- depends_on
def _dep(s):
    return _has(s, "app/main.tf", r"resource\s+\"aws_instance\"\s+\"app\"\s*\{[^}]*depends_on\s*=\s*\[[^\]]*aws_iam_role_policy\.app")


@_on("terraform", "tf-depends-on-hidden-order")
def _tfdep(state, args):
    if args[:1] != ["apply"]:
        return fail("usage: terraform apply")
    if not _dep(state):
        return fail("aws_instance.app: Creating...\nError: user data failed: AccessDenied reading s3://fixitlab-config/app.env (the role policy was not attached yet)")
    return ok("aws_iam_role_policy.app: Creation complete\naws_instance.app: Creation complete\nApply complete! Resources: 2 added.")


_lab("tf-depends-on-hidden-order", "easy", "Instance Boots Before It Has Permission",
     ticket="INC-9936: first-time applies fail: the instance's start script reads S3 before the role policy exists. Nothing in the arguments links them.",
     symptom="AccessDenied during apply.", goal="Terraform creates the policy before the instance.",
     files={"app/main.tf": 'resource "aws_iam_role_policy" "app" {\n  role   = "app-role"\n  policy = file("read-config.json")\n}\n\nresource "aws_instance" "app" {\n  ami                  = "ami-rhel9"\n  iam_instance_profile = "app-profile"\n  user_data            = file("start.sh")\n}\n'},
     tasks=[("The instance declares depends_on the role policy", _dep), ("The policy resource is still managed", lambda s: _dep(s) and _has(s, "app/main.tf", r"resource\s+\"aws_iam_role_policy\"\s+\"app\"")), ("terraform apply succeeds", _dep)],
     keep=("The instance keeps its profile and start script", lambda s: _has(s, "app/main.tf", r"iam_instance_profile\s*=\s*\"app-profile\"") and _has(s, "app/main.tf", r"user_data\s*=\s*file\(\"start\.sh\"\)")),
     fix=[f"sed -i 's|  ami                  = \"ami-rhel9\"|  ami                  = \"ami-rhel9\"\\n  depends_on           = [aws_iam_role_policy.app]|' {ROOT}/app/main.tf", "terraform apply"],
     partial=[["terraform apply"]],
     damage=[[f"sed -i '/user_data/d' {ROOT}/app/main.tf"]],
     hints=["Run `terraform apply` and read what fails.", "Terraform orders by references; here there is none.", "Add `depends_on` to the instance."], learn=["depends_on", "Implicit and explicit dependencies"], bins=("terraform",))
