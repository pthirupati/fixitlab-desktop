"""Lab text for the graded DevOps labs around the FixItLab support assistant; see cicd_lab_authoring.py for the field list."""

_TAGS = ["fix", "hands-on", "devops", "ci-cd", "supportbot"]

SPECS = {
    "devops-supportbot-eval-gate": {
        "title": "The Support Assistant Shipped Made-Up Answers on a Green Pipeline",
        "difficulty": "medium", "minutes": 25, "xp": 160, "priority": "High",
        "summary": "Make the answer-quality evals block a release, fix the setting they catch and ship a passing build.",
        "symptom": "After a tuning change the FixItLab support assistant answers questions it has no document for. The release pipeline was green.",
        "objectives": [
            "Read the release run and find why a failing eval did not stop it",
            "Make deploy depend on the evals and let the eval step fail the job",
            "Fix the retrieval setting the eval catches and release a passing build",
        ],
        "hints": [
            (0, "Open the latest release run and read the log of the evals job line by line, not just its green tick."),
            (10, "A command followed by || something succeeds even when the command fails. Also check which jobs `needs` which."),
            (25, "Remove the fallback after npm test and make build wait for evals, so a red eval stops everything after it."),
            (40, "Now the run is red for the right reason. The failing eval names a question that should be refused; the setting that controls refusals is in config/retrieval.json."),
            (60, "A minScore of 0 lets any chunk answer any question. Restore a score floor of 1.0 and commit to main."),
        ],
        "solution": "In .github/workflows/release.yml run `npm test` with no fallback and add `needs: evals` to build; set minScore back to 1.0 in config/retrieval.json.",
        "fail": "The evals still cannot stop a release, the current commit does not pass them, or supportbot is not running that commit.",
        "tags": _TAGS + ["evals", "quality-gate"],
        "learn": ["How a swallowed exit code hides a failure", "Gating a deployment on quality evals", "Why retrieval needs a score floor"],
    },
    "devops-supportbot-change-approval": {
        "title": "A Hotfix Reached Production With Nobody's Approval",
        "difficulty": "hard", "minutes": 30, "xp": 180, "priority": "High",
        "summary": "Put the change policy into the production environment and release through an approved run.",
        "symptom": "supportbot releases go to production without any approval and the cluster credential is readable by every workflow. docs/change-policy.md says what is required.",
        "objectives": [
            "Read docs/change-policy.md and compare it with the repository settings",
            "Require platform-lead's review, restrict production to main and scope KUBE_CONFIG to the environment",
            "Make the deploy job use the environment, then approve the release",
        ],
        "hints": [
            (0, "Open the Settings tab and compare the production environment and the secrets with docs/change-policy.md."),
            (10, "An environment protects only the jobs that name it, and a repository secret is visible to every job."),
            (25, "Add platform-lead as a required reviewer, allow only main, and delete the repository copy of KUBE_CONFIG (keep the environment one)."),
            (40, "Add `environment: production` to the deploy job in .github/workflows/release.yml and commit."),
            (60, "The new run stops and waits for review. Open it and approve the deployment to production."),
        ],
        "solution": "Set reviewers platform-lead and branches main on environment production, delete the repository-scoped KUBE_CONFIG, add environment: production to the deploy job, commit and approve the run.",
        "fail": "A rule of the change policy is missing, or the current commit has not been released through an approved run.",
        "tags": _TAGS + ["change-management", "environments", "secrets"],
        "learn": ["GitHub environments as change approval", "Scoping deployment credentials", "Restricting which branches deploy"],
    },
}
