"""Lab text for the graded GitOps lab around the FixItLab support assistant; see cicd_lab_authoring.py for the field list."""

SPECS = {
    "gitops-supportbot-wrong-overlay": {
        "title": "Production Is Running the Staging Release of the Support Assistant",
        "difficulty": "medium", "minutes": 20, "xp": 140, "priority": "Critical",
        "summary": "Make production match the approved change CHG0042 through Git and Argo CD.",
        "symptom": "Customers report made-up answers and supportbot has one pod. CHG0042 approved version 1.4.0 with 3 replicas.",
        "objectives": [
            "Compare the running workload with changes/CHG0042.md",
            "Point the Argo CD application at the production manifests and sync",
            "Fix what stops the approved image from running and finish Synced and Healthy",
        ],
        "hints": [
            (0, "Open the supportbot-prod application and read which path of the repository it renders."),
            (10, "The application is named for production; its source should be the production directory."),
            (25, "Edit the application: spec.source.path should be apps/supportbot/production. Then sync."),
            (40, "The new pods cannot pull their image. Compare the tag in the production Deployment with the tags in the Registry tab."),
            (60, "The registry has 1.4.0, not v1.4.0. Fix the tag in apps/supportbot/production/deployment.yaml, commit and sync again."),
        ],
        "solution": "Set the application's source path to apps/supportbot/production, change the image tag to 1.4.0 in Git, and sync.",
        "fail": "The application still renders staging, the approved image is not running, or production is not Synced and Healthy with 3 replicas.",
        "tags": ["fix", "hands-on", "gitops", "kubernetes", "argocd", "supportbot"],
        "learn": ["Checking what an Argo CD application actually renders", "Tracing a release to its change record", "Diagnosing ImagePullBackOff from tags"],
    },
}
