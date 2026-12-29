"""The simulated git and AWS refuse and keep what the real ones do; the lessons about recovery depend on it."""
from django.test import SimpleTestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import get_lesson


class _Shell(SimpleTestCase):
    lesson = "git-review-before-commit"

    def setUp(self):
        self.env = runtime.LessonEnv(get_lesson(self.lesson))

    def sh(self, command, code=0):
        output, got = self.env.run(command)
        self.assertEqual(got, code, f"{command}\n{output}")
        return output


class GitTests(_Shell):
    def setUp(self):
        super().setUp()
        for command in ("git init /root/r", "cd /root/r", "echo one > a.txt", "git add a.txt", "git commit -m base"):
            self.sh(command)

    def test_switching_keeps_uncommitted_work_and_removes_files_the_branch_lacks(self):
        for command in ("git switch -c other", "echo two > a.txt", "echo new > b.txt", "git add .", "git commit -m other"):
            self.sh(command)
        self.sh("git switch main")
        self.sh("cat b.txt", 1)
        self.sh("echo mine > a.txt")
        self.assertIn("would be overwritten", self.sh("git switch other", 1))
        self.assertEqual(self.sh("cat a.txt").strip(), "mine")

    def test_revert_undoes_one_commit_and_keeps_later_ones(self):
        for command in ("echo bad > bad.txt", "git add .", "git commit -m bad", "echo keep > keep.txt", "git add .", "git commit -m later"):
            self.sh(command)
        self.sh("git revert HEAD~1")
        self.sh("cat bad.txt", 1)
        self.assertEqual(self.sh("cat keep.txt").strip(), "keep")

    def test_a_conflicting_merge_can_be_aborted(self):
        for command in ("git switch -c other", "echo theirs > a.txt", "git commit -a -m theirs", "git switch main",
                        "echo ours > a.txt", "git commit -a -m ours"):
            self.sh(command)
        self.sh("git merge other", 1)
        self.assertIn("<<<<<<< HEAD", self.sh("cat a.txt"))
        self.sh("git merge --abort")
        self.assertEqual(self.sh("cat a.txt").strip(), "ours")

    def test_an_unmerged_branch_is_not_deleted_by_accident(self):
        for command in ("git switch -c other", "echo two > a.txt", "git commit -a -m two", "git switch main"):
            self.sh(command)
        self.assertIn("not fully merged", self.sh("git branch -d other", 1))
        self.sh("git branch -D other")


class GitRemoteTests(_Shell):
    lesson = "git-push-rejected"

    def test_a_push_that_would_lose_commits_is_refused(self):
        self.assertIn("rejected", self.sh("git push", 1))
        self.assertIn("divergent", self.sh("git pull", 128))
        self.sh("git pull --rebase")
        self.sh("git push")


class S3VersionTests(_Shell):
    lesson = "aws-recover-from-versioning"

    def test_deleting_in_a_versioned_bucket_keeps_the_object(self):
        key = "--bucket fixitlab-finance-reports --key 2026/q3-summary.pdf"
        self.sh(f"aws s3api delete-object {key}")
        listed = self.sh("aws s3api list-object-versions --bucket fixitlab-finance-reports --prefix 2026/q3")
        self.assertIn("DeleteMarkers", listed)
        self.assertIn("Versions", listed)


class VolumeTests(_Shell):
    lesson = "aws-add-a-data-disk"

    def test_a_snapshot_restores_to_a_volume_that_cannot_shrink_or_cross_zones(self):
        self.sh("aws ec2 create-snapshot --volume-id vol-0orderroot00001")
        snap = "$(aws ec2 describe-snapshots --query 'Snapshots[0].SnapshotId' --output text)"
        self.sh(f"aws ec2 create-volume --availability-zone us-east-1a --size 10 --snapshot-id {snap}", 254)
        self.assertIn("40", self.sh(f"aws ec2 create-volume --availability-zone us-east-1a --snapshot-id {snap} ; "
                                    "aws ec2 describe-volumes --query 'Volumes[].Size' --output text"))
        self.assertIn("ZoneMismatch", self.sh(
            "aws ec2 attach-volume --volume-id vol-0spare00000001 --instance-id i-0eee5555orders0001 --device /dev/sdf", 254))


class IamDeleteTests(_Shell):
    lesson = "aws-leaked-access-key"

    def test_a_user_with_access_keys_cannot_be_deleted(self):
        self.assertIn("DeleteConflict", self.sh("aws iam delete-user --user-name support-temp", 254))


class ControlNodeTests(_Shell):
    lesson = "ansible-debug-a-failing-play"

    def test_sed_edits_a_project_file_like_sed(self):
        self.sh("sed -i 's/hosts: webserver$/hosts: webservers/' time.yml")
        self.assertIn("hosts: webservers\n", self.sh("cat time.yml") + "\n")
        self.sh("sed -i 's/x/y/' missing.yml", 2)

    def test_an_ad_hoc_module_may_be_named_in_full(self):
        self.assertIn("web01", self.sh("ansible web01 -m ansible.builtin.command -a 'hostname'"))


class VaultFileTests(_Shell):
    lesson = "ansible-vault-secrets"

    def test_a_wholly_encrypted_vars_file_is_read_with_the_password(self):
        self.sh("ansible-vault encrypt secrets.yml --vault-password-file .vault_pass")
        output, code = self.env.run("ansible-playbook payment.yml")
        self.assertNotEqual(code, 0, output)
        self.assertIn("no vault secrets", output)
        self.sh("ansible-playbook payment.yml --vault-password-file .vault_pass")
