# Tutorial gaps: delivery, data, security, programming and business technologies

Measured from `site/data/tutorials` before and after the lesson notes in `backend/apps/tutorials/notes_dev`.
Infrastructure, cloud, GPU, Linux, container and network tracks are covered in `TUTORIAL-GAPS-infra.md`.

## Summary

- Tutorials in scope: 617
- Tutorials with written lesson notes (concept and why, worked example, failures, use at work, some written quiz questions): 208
- Tutorials still thin (no notes and under 300 words of their own): 369
- Neither (standalone guides and older authored pages, not changed, but with some text of their own): 40

The written notes add roughly 100 to 300 words of lesson-specific text each. That closes the missing parts
listed above, but it is well short of GPU Academy depth and does not by itself make a course complete from
beginner to production.

Since this measurement, 193 of the thin tutorials have been written in full in
`backend/apps/tutorials/authored_ops/` (the operations, delivery and security courses, the simulation course and
three short guides). Their rows in the tables below are out of date; `tests/test_authored_ops.py` checks them.

## How it is measured

- **own**: average words in paragraphs that appear in fewer than three tutorials. Template text does not count.
- **why**, **fail**, **work**: tutorials whose own text explains why, covers failures, or covers use at work.
- **diagram**, **example**: tutorials with a diagram or code block not shared with two or more others.
- **quiz**: tutorials with at least three questions of their own.
- The three new courses (service mesh, OpenTelemetry, FDE) keep why and failures in their Overview and
  pitfalls sections, so those two columns are set by hand for them.
- These are keyword and uniqueness checks. They do not judge technical depth or cover beginner-to-production breadth.

## By course (before > after)

| Course | Tutorials | With notes | Still thin | own | why | diagram | example | fail | work | quiz |
|---|---|---|---|---|---|---|---|---|---|---|
| ansible-automation-zero-hero | 10 | 10 | 0 | 57 > 207 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 |
| argocd-gitops-zero-hero | 10 | 10 | 0 | 38 > 141 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| data-science-zero-hero | 10 | 10 | 0 | 24 > 121 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 4 |
| devops-engineering-zero-hero | 10 | 10 | 0 | 29 > 149 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| devsecops-zero-hero | 10 | 10 | 0 | 42 > 164 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 4 |
| fde-zero-hero | 6 | 6 | 0 | - > 220 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 |
| git-cicd-zero-hero | 10 | 10 | 0 | 125 > 270 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| github-actions-zero-hero | 10 | 10 | 0 | 65 > 151 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 1 |
| gitlab-cicd-zero-hero | 10 | 10 | 0 | 85 > 169 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| guides-ai-agents | 3 | 0 | 0 | 852 > 852 | 0 > 0 | 0 > 0 | 3 > 3 | 0 > 0 | 1 > 1 | 3 > 3 |
| guides-cybersecurity | 3 | 0 | 0 | 1076 > 1076 | 0 > 0 | 0 > 0 | 3 > 3 | 0 > 0 | 1 > 1 | 3 > 3 |
| guides-data-science | 3 | 0 | 0 | 657 > 657 | 0 > 0 | 0 > 0 | 3 > 3 | 0 > 0 | 0 > 0 | 3 > 3 |
| guides-devops | 3 | 0 | 0 | 1049 > 1049 | 0 > 0 | 0 > 0 | 3 > 3 | 0 > 0 | 2 > 2 | 3 > 3 |
| guides-mysql | 2 | 0 | 0 | 790 > 790 | 0 > 0 | 0 > 0 | 2 > 2 | 0 > 0 | 0 > 0 | 2 > 2 |
| guides-node-js | 2 | 0 | 0 | 830 > 830 | 0 > 0 | 0 > 0 | 2 > 2 | 0 > 0 | 0 > 0 | 2 > 2 |
| guides-postgresql | 6 | 0 | 0 | 897 > 897 | 0 > 0 | 0 > 0 | 6 > 6 | 0 > 0 | 1 > 1 | 6 > 6 |
| guides-python | 4 | 0 | 0 | 705 > 722 | 0 > 0 | 0 > 0 | 4 > 4 | 0 > 0 | 2 > 2 | 4 > 4 |
| guides-react | 2 | 0 | 0 | 886 > 886 | 1 > 1 | 2 > 2 | 2 > 2 | 0 > 0 | 1 > 1 | 2 > 2 |
| guides-sqlite | 2 | 0 | 0 | 770 > 770 | 0 > 0 | 2 > 2 | 2 > 2 | 0 > 0 | 0 > 0 | 2 > 2 |
| helm-charts-zero-hero | 10 | 10 | 0 | 25 > 109 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| jenkins-cicd-zero-hero | 10 | 10 | 0 | 62 > 153 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 7 |
| monitoring-observability-zero-hero | 10 | 10 | 0 | 51 > 179 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 |
| mysql-dba-zero-hero | 10 | 10 | 0 | 135 > 240 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 3 |
| nginx-loadbalancing-zero-hero | 10 | 10 | 0 | 29 > 123 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| opentelemetry-zero-hero | 6 | 6 | 0 | - > 245 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 |
| peoplesoft-zero-hero | 10 | 10 | 0 | 39 > 173 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| postgresql-dba-zero-hero | 10 | 10 | 0 | 115 > 264 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 4 |
| prompt-engineering-zero-hero | 10 | 10 | 0 | 0 > 115 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 5 |
| python-devops-zero-hero | 10 | 10 | 0 | 75 > 175 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 |
| security-engineering-zero-hero | 10 | 10 | 0 | 5 > 133 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 6 |
| service-mesh-zero-hero | 6 | 6 | 0 | - > 303 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 | - > 6 |
| soc-operations-zero-hero | 10 | 10 | 0 | 39 > 167 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 10 | 0 > 4 |
| guides-ansible | 4 | 0 | 1 | 630 > 630 | 0 > 0 | 0 > 0 | 4 > 4 | 0 > 0 | 0 > 0 | 4 > 4 |
| guides-git | 4 | 0 | 1 | 771 > 771 | 0 > 0 | 0 > 0 | 4 > 4 | 0 > 0 | 0 > 0 | 4 > 4 |
| guides-simulation | 1 | 0 | 1 | 246 > 246 | 0 > 0 | 1 > 1 | 0 > 0 | 0 > 0 | 0 > 0 | 1 > 1 |
| database-engineering-zero-hero | 10 | 0 | 7 | 170 > 170 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| frontend-web-zero-hero | 10 | 0 | 9 | 74 > 73 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| backend-api-zero-hero | 10 | 0 | 10 | 58 > 56 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| bitbucket-git-zero-hero | 10 | 0 | 10 | 62 > 62 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| cloudformation-iac-zero-hero | 10 | 0 | 10 | 47 > 47 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| containerd-runtime-zero-hero | 10 | 0 | 10 | 79 > 79 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| css-styling-zero-hero | 10 | 0 | 10 | 11 > 11 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| cybersecurity-zero-hero | 10 | 0 | 10 | 41 > 38 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| django-backend-zero-hero | 10 | 0 | 10 | 24 > 24 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| elk-stack-zero-hero | 10 | 0 | 10 | 59 > 59 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| expressjs-api-zero-hero | 10 | 0 | 10 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| fastapi-backend-zero-hero | 10 | 0 | 10 | 46 > 46 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| fixitlab-simulation-zero-hero | 10 | 0 | 10 | 57 > 54 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| github-actions-ci-zero-hero | 10 | 0 | 10 | 75 > 75 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| gitlab-cicd-pipelines-zero-hero | 10 | 0 | 10 | 75 > 75 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| grafana-visualization-zero-hero | 10 | 0 | 10 | 59 > 59 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| html-web-zero-hero | 10 | 0 | 10 | 3 > 3 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| iam-identity-zero-hero | 10 | 0 | 10 | 69 > 69 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| jaeger-tracing-zero-hero | 10 | 0 | 10 | 59 > 59 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| java-zero-hero | 10 | 0 | 10 | 64 > 64 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| javascript-language-zero-hero | 10 | 0 | 10 | 4 > 4 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| loki-logging-zero-hero | 10 | 0 | 10 | 39 > 39 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| mongodb-dba-zero-hero | 10 | 0 | 10 | 44 > 44 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| nextjs-fullstack-zero-hero | 10 | 0 | 10 | 30 > 30 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 1 > 1 | 0 > 0 |
| nodejs-express-zero-hero | 10 | 0 | 10 | 50 > 50 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| nodejs-zero-hero | 10 | 0 | 10 | 23 > 23 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| openshift-platform-zero-hero | 10 | 0 | 10 | 86 > 86 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| packer-images-zero-hero | 10 | 0 | 10 | 67 > 66 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| podman-containers-zero-hero | 10 | 0 | 10 | 113 > 113 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| prometheus-grafana-zero-hero | 10 | 0 | 10 | 92 > 92 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| pulumi-iac-zero-hero | 10 | 0 | 10 | 38 > 38 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| react-frontend-zero-hero | 10 | 0 | 10 | 34 > 32 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| redis-caching-zero-hero | 10 | 0 | 10 | 71 > 69 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| siem-engineering-zero-hero | 10 | 0 | 10 | 11 > 11 | 0 > 0 | 1 > 1 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| sqlite-embedded-zero-hero | 10 | 0 | 10 | 85 > 85 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| tempo-tracing-zero-hero | 10 | 0 | 10 | 50 > 50 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |
| typescript-zero-hero | 10 | 0 | 10 | 1 > 1 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 | 0 > 0 |

## Still missing, per tutorial

Only tutorials that still lack something are listed.

| Tutorial | Level | own words | Missing |
|---|---|---|---|
| argocd-gitops-zero-hero-m03-sync-policies-and-hooks | intermediate | 135 | quiz of its own |
| argocd-gitops-zero-hero-m04-helm-and-kustomize-apps | intermediate | 125 | quiz of its own |
| argocd-gitops-zero-hero-m05-multi-cluster-management | advanced | 132 | quiz of its own |
| argocd-gitops-zero-hero-m06-sso-and-rbac | advanced | 137 | quiz of its own |
| argocd-gitops-zero-hero-m10-enterprise-gitops-platforms | advanced | 128 | quiz of its own |
| backend-api-zero-hero-m01-http-rest-and-openapi | beginner | 65 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m02-node.js-and-express.js | beginner | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m03-python-fastapi-services | intermediate | 141 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m04-django-orm-and-admin | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m05-authentication-and-jwt | advanced | 152 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m06-database-integration-patterns | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m07-caching-and-message-queues | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m08-observability-and-tracing | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m09-load-testing-and-scaling | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| backend-api-zero-hero-m10-enterprise-api-governance | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m01-repositories-and-branching | beginner | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m02-pull-requests-and-merge-checks | beginner | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m03-bitbucket-pipelines | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m04-runners-and-caches | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m05-deployment-environments | advanced | 140 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m06-security-scanning | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m07-integrations-and-webhooks | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m08-monorepo-patterns | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m09-data-center-vs-cloud | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| bitbucket-git-zero-hero-m10-enterprise-git-governance | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m01-templates-and-stacks | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m02-parameters-and-mappings | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m03-resources-and-dependencies | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m04-nested-stacks-and-modules | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m05-change-sets-and-drift | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m06-stacksets-multi-account | advanced | 221 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m07-iam-and-security | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m08-ci-cd-integration | advanced | 33 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m09-troubleshooting-failures | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cloudformation-iac-zero-hero-m10-enterprise-landing-zones | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m01-containerd-architecture | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m02-ctr-cli-and-namespaces | beginner | 127 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m03-cri-with-kubernetes | intermediate | 38 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m04-image-pull-and-unpack | intermediate | 105 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m05-snapshots-and-overlays | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m06-crictl-debugging-pods | advanced | 184 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m07-registry-configuration | advanced | 105 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m08-security-and-seccomp | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m09-performance-tuning | advanced | 235 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| containerd-runtime-zero-hero-m10-enterprise-container-hosts | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m01-selectors-and-the-cascade | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m02-box-model-and-layout-flow | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m03-flexbox-for-components | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m04-css-grid-for-pages | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m05-responsive-design-and-media-queries | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m06-typography-and-color-systems | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m07-animations-and-transitions | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m08-css-variables-and-theming | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m09-performance-and-critical-css | advanced | 113 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| css-styling-zero-hero-m10-enterprise-design-tokens | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m01-network-security-fundamentals | beginner | 151 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m02-linux-hardening-and-auditing | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m03-cloud-security-and-shared-responsibility | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m04-devsecops-in-ci-cd | intermediate | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m05-kubernetes-security-psa-rbac | advanced | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m06-iam-mfa-and-zero-trust | advanced | 38 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m07-soc-operations-and-playbooks | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m08-siem-detection-engineering | advanced | 164 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m09-incident-response-and-forensics | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| cybersecurity-zero-hero-m10-enterprise-compliance-programs | advanced | 14 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| data-science-zero-hero-m01-numpy-arrays-and-vectorization | beginner | 110 | quiz of its own |
| data-science-zero-hero-m04-scikit-learn-pipelines | intermediate | 229 | quiz of its own |
| data-science-zero-hero-m05-feature-engineering | advanced | 90 | quiz of its own |
| data-science-zero-hero-m06-model-evaluation-and-bias | advanced | 134 | quiz of its own |
| data-science-zero-hero-m08-productionizing-notebooks | advanced | 118 | quiz of its own |
| data-science-zero-hero-m10-enterprise-analytics-platforms | advanced | 105 | quiz of its own |
| database-engineering-zero-hero-m01-relational-model-and-acid | beginner | 373 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m02-postgresql-administration | beginner | 114 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m03-mysql-and-innodb-tuning | intermediate | 81 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m04-sqlite-embedded-workloads | intermediate | 280 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m05-mongodb-document-design | advanced | 53 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m06-redis-caching-patterns | advanced | 56 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m07-backups-pitr-and-restore-drills | advanced | 355 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m08-replication-and-high-availability | advanced | 338 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m09-security-auditing-and-compliance | advanced | 30 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| database-engineering-zero-hero-m10-enterprise-dba-operations | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| devops-engineering-zero-hero-m01-devops-culture-and-dora-metrics | beginner | 158 | quiz of its own |
| devops-engineering-zero-hero-m04-infrastructure-as-code-foundations | intermediate | 130 | quiz of its own |
| devops-engineering-zero-hero-m06-containerization-and-orchestration | advanced | 110 | quiz of its own |
| devops-engineering-zero-hero-m09-platform-engineering-and-idp | advanced | 255 | quiz of its own |
| devops-engineering-zero-hero-m10-enterprise-release-governance | advanced | 123 | quiz of its own |
| devsecops-zero-hero-m01-shift-left-security-culture | beginner | 136 | quiz of its own |
| devsecops-zero-hero-m02-sast-in-ci-pipelines | beginner | 156 | quiz of its own |
| devsecops-zero-hero-m04-container-image-scanning | intermediate | 247 | quiz of its own |
| devsecops-zero-hero-m06-dast-and-penetration-testing | advanced | 242 | quiz of its own |
| devsecops-zero-hero-m09-runtime-security-falco | advanced | 143 | quiz of its own |
| devsecops-zero-hero-m10-enterprise-devsecops-programs | advanced | 104 | quiz of its own |
| django-backend-zero-hero-m01-models-orm-and-migrations | beginner | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m02-views-urls-and-templates | beginner | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m03-admin-and-auth | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m04-rest-with-drf | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m05-celery-and-async-tasks | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m06-caching-and-sessions | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m07-testing-and-fixtures | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m08-security-hardening | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m09-deployment-and-scaling | advanced | 231 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| django-backend-zero-hero-m10-enterprise-django-ops | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m01-elasticsearch-cluster-topology | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m02-index-templates-and-mappings | beginner | 234 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m03-logstash-pipelines-and-grok | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m04-kibana-dashboards-and-discover | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m05-beats-and-elastic-agent | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m06-ilm-and-retention-policies | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m07-security-and-rbac | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m08-cross-cluster-search | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m09-performance-tuning | advanced | 141 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| elk-stack-zero-hero-m10-enterprise-log-analytics | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m01-express-app-structure | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m02-routing-and-route-params | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m03-middleware-chain-patterns | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m04-body-parsing-and-validation | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m05-error-handling-middleware | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m06-authentication-and-sessions | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m07-rest-api-design | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m08-testing-with-supertest | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m09-production-hardening | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| expressjs-api-zero-hero-m10-enterprise-node-apis | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m01-path-and-query-params | beginner | 239 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m02-pydantic-models | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m03-dependency-injection | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m04-async-endpoints | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m05-authentication-and-oauth2 | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m06-database-integration | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m07-testing-with-pytest | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m08-openapi-and-clients | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m09-deployment-with-uvicorn | advanced | 229 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fastapi-backend-zero-hero-m10-enterprise-api-platforms | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m01-simulation-engine-overview | beginner | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m02-terminal-vs-gui-labs | beginner | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m03-validation-and-grading | intermediate | 76 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m04-cross-technology-sessions | intermediate | 161 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m05-hints-and-scoring | advanced | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m06-simulator-launcher | advanced | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m07-terraform-and-awx-sims | advanced | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m08-monitoring-simulators | advanced | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m09-windows-and-vmware-gui | advanced | 25 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| fixitlab-simulation-zero-hero-m10-enterprise-training-deployment | advanced | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m01-html-semantics-and-accessibility | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m02-css-layout-flex-and-grid | beginner | 37 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m03-javascript-es6+-fundamentals | intermediate | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m04-typescript-types-and-tooling | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m05-react-components-and-hooks | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m06-state-management-patterns | advanced | 144 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m07-next.js-routing-and-ssr | advanced | 36 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m08-testing-and-performance | advanced | 337 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m09-security-xss-csp-auth | advanced | 36 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| frontend-web-zero-hero-m10-enterprise-design-systems | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| git-cicd-zero-hero-m03-pull-requests-and-code-review | intermediate | 174 | quiz of its own |
| git-cicd-zero-hero-m04-github-actions---gitlab-ci-basics | intermediate | 185 | quiz of its own |
| git-cicd-zero-hero-m06-artifact-promotion-and-environments | advanced | 156 | quiz of its own |
| git-cicd-zero-hero-m09-quality-gates:-lint-test-sast | advanced | 175 | quiz of its own |
| git-cicd-zero-hero-m10-release-engineering-at-scale | advanced | 131 | quiz of its own |
| github-actions-ci-zero-hero-m01-workflow-syntax-and-triggers | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m02-jobs-steps-and-actions | beginner | 36 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m03-runners-and-environments | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m04-secrets-and-oidc-to-cloud | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m05-matrix-builds-and-caching | advanced | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m06-reusable-workflows | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m07-container-and-service-jobs | advanced | 270 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m08-security-scanning-in-ci | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m09-deployment-strategies | advanced | 140 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-ci-zero-hero-m10-enterprise-actions-governance | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| github-actions-zero-hero-m01-repositories-branches-and-protection-rul | beginner | 267 | quiz of its own |
| github-actions-zero-hero-m02-pull-requests-and-code-review | beginner | 95 | quiz of its own |
| github-actions-zero-hero-m03-github-actions-workflow-syntax | intermediate | 125 | quiz of its own |
| github-actions-zero-hero-m04-runners-secrets-and-environments | intermediate | 132 | quiz of its own |
| github-actions-zero-hero-m05-reusable-workflows-and-composites | advanced | 101 | quiz of its own |
| github-actions-zero-hero-m06-matrix-builds-and-caching | advanced | 209 | quiz of its own |
| github-actions-zero-hero-m07-oidc-to-cloud-deployments | advanced | 214 | quiz of its own |
| github-actions-zero-hero-m09-monorepo-and-release-automation | advanced | 118 | quiz of its own |
| github-actions-zero-hero-m10-enterprise-org-policies-and-audit | advanced | 133 | quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m01-pipeline-architecture | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m02-stages-jobs-and-artifacts | beginner | 36 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m03-runners-and-executors | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m04-variables-and-environments | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m05-container-registry-in-ci | advanced | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m06-security-and-compliance-jobs | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m07-multi-project-pipelines | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m08-review-apps-and-merge-trains | advanced | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m09-performance-and-caching | advanced | 269 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-pipelines-zero-hero-m10-enterprise-gitlab-ci-ops | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| gitlab-cicd-zero-hero-m03-runners-and-executor-types | intermediate | 129 | quiz of its own |
| gitlab-cicd-zero-hero-m06-security-scanning-and-compliance | advanced | 114 | quiz of its own |
| gitlab-cicd-zero-hero-m07-merge-trains-and-review-apps | advanced | 216 | quiz of its own |
| gitlab-cicd-zero-hero-m08-multi-project-pipelines | advanced | 110 | quiz of its own |
| gitlab-cicd-zero-hero-m09-geo-and-disaster-recovery | advanced | 343 | quiz of its own |
| grafana-visualization-zero-hero-m01-grafana-architecture-and-plugins | beginner | 100 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m02-datasources-and-authentication | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m03-dashboard-design-and-variables | intermediate | 105 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m04-panels-alerts-and-annotations | intermediate | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m05-explore-and-ad-hoc-queries | advanced | 144 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m06-loki-log-dashboards | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m07-tempo-trace-correlation | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m08-rbac-and-organization | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m09-performance-and-scaling | advanced | 237 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| grafana-visualization-zero-hero-m10-enterprise-observability-design | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| building-workflows-with-node-graph-automation | intermediate | 762 | why, diagram of its own, failures |
| how-llm-agents-work-loop-tools-memory | beginner | 901 | why, diagram of its own, failures, use at work |
| mcp-connecting-tools-to-models | intermediate | 895 | why, diagram of its own, failures, use at work |
| ansible-automation-introduction | intermediate | 280 | why, diagram of its own, failures, use at work |
| ansible-inventories-and-ad-hoc-commands | beginner | 695 | why, diagram of its own, failures, use at work |
| ansible-playbooks-and-tasks | intermediate | 737 | why, diagram of its own, failures, use at work |
| ansible-roles-variables-and-templates | advanced | 810 | why, diagram of its own, failures, use at work |
| linux-hardening-ssh-security | beginner | 828 | why, diagram of its own, failures, use at work |
| nmap-network-reconnaissance-intro | advanced | 1080 | why, diagram of its own, failures, use at work |
| owasp-top-10-web-app-security | intermediate | 1321 | why, diagram of its own, failures |
| data-wrangling-python-standard-library | beginner | 541 | why, diagram of its own, failures, use at work |
| from-data-to-dashboard-aggregation-chart-choice | intermediate | 732 | why, diagram of its own, failures, use at work |
| sql-for-analytics-group-by-window-functions | intermediate | 699 | why, diagram of its own, failures, use at work |
| cicd-first-github-actions-pipeline | beginner | 869 | why, diagram of its own, failures, use at work |
| infrastructure-as-code-basics | intermediate | 1016 | why, diagram of its own, failures |
| observability-fundamentals-metrics-logs-alerts | advanced | 1264 | why, diagram of its own, failures |
| git-everyday-workflow-add-commit-branch-merge | beginner | 944 | why, diagram of its own, failures, use at work |
| git-rebase-and-resolving-merge-conflicts | intermediate | 825 | why, diagram of its own, failures, use at work |
| git-undoing-mistakes-reset-revert-reflog | advanced | 1036 | why, diagram of its own, failures, use at work |
| git-version-control-essentials | beginner | 281 | why, diagram of its own, failures, use at work |
| mysql-getting-started-databases-tables-crud | beginner | 858 | why, diagram of its own, failures, use at work |
| mysql-joins-and-indexes-explained | intermediate | 722 | why, diagram of its own, failures, use at work |
| nodejs-async-and-building-an-http-api | intermediate | 863 | why, diagram of its own, failures, use at work |
| nodejs-fundamentals-runtime-modules-npm | beginner | 797 | why, diagram of its own, failures, use at work |
| postgresql-getting-started-psql-and-tables | beginner | 614 | why, diagram of its own, failures, use at work |
| postgresql-indexes-and-explain-faster-queries | intermediate | 1178 | why, diagram of its own, failures |
| postgresql-querying-data-select-where-join-group-by | beginner | 1265 | why, diagram of its own, failures, use at work |
| postgresql-sql-basics | beginner | 329 | why, diagram of its own, failures, use at work |
| postgresql-transactions-and-acid | advanced | 1351 | why, diagram of its own, failures, use at work |
| postgresql-window-functions-and-ctes | advanced | 649 | why, diagram of its own, failures, use at work |
| python-data-structures-lists-dicts-sets | beginner | 952 | why, diagram of its own, failures, use at work |
| python-files-exceptions-and-modules | advanced | 900 | why, diagram of its own, failures |
| python-functions-and-comprehensions | intermediate | 735 | why, diagram of its own, failures |
| python-fundamentals-for-beginners | beginner | 301 | why, diagram of its own, failures, use at work |
| react-fundamentals-components-jsx-props-state | beginner | 908 | failures, use at work |
| react-hooks-effects-and-data-fetching | intermediate | 865 | why, failures |
| simulation-engine-zero-to-hero | beginner | 246 | why, example of its own, failures, use at work |
| sqlite-getting-started-zero-config-database | beginner | 864 | why, failures, use at work |
| sqlite-transactions-constraints-and-performance | intermediate | 676 | why, failures, use at work |
| helm-charts-zero-hero-m02-templates-values-and-helpers | beginner | 95 | quiz of its own |
| helm-charts-zero-hero-m05-testing-with-helm-unittest | advanced | 79 | quiz of its own |
| helm-charts-zero-hero-m06-oci-registries-and-signing | advanced | 90 | quiz of its own |
| helm-charts-zero-hero-m08-multi-env-promotion | advanced | 75 | quiz of its own |
| helm-charts-zero-hero-m10-enterprise-chart-governance | advanced | 81 | quiz of its own |
| html-web-zero-hero-m01-document-structure-and-doctype | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m02-semantic-elements-and-accessibility | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m03-forms-inputs-and-validation | intermediate | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m04-tables-and-structured-data | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m05-media-audio-and-video | advanced | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m06-meta-tags-and-seo-basics | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m07-microdata-and-schema.org | advanced | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m08-email-html-constraints | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m09-security-csp-sanitization | advanced | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| html-web-zero-hero-m10-enterprise-content-standards | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m01-identity-lifecycle | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m02-authentication-factors-and-mfa | beginner | 59 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m03-sso-with-saml-and-oidc | intermediate | 157 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m04-rbac-and-abac-models | intermediate | 157 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m05-cloud-iam-aws-azure-gcp | advanced | 37 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m06-service-accounts-and-workload-id | advanced | 144 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m07-privileged-access-management | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m08-access-reviews-and-audits | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m09-zero-trust-identity | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| iam-identity-zero-hero-m10-enterprise-iam-architecture | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m01-distributed-tracing-concepts | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m02-jaeger-components | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m03-instrumentation-libraries | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m04-context-propagation | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m05-storage-backends | advanced | 135 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m06-ui-and-dependency-graphs | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m07-kubernetes-deployment | advanced | 135 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m08-performance-tuning | advanced | 138 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m09-security-practices | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jaeger-tracing-zero-hero-m10-enterprise-tracing-ops | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m01-jdk-jvm-and-project-structure | beginner | 36 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m02-types-control-flow-and-oop-basics | beginner | 37 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m03-collections-generics-and-streams | intermediate | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m04-exceptions-logging-and-testing | intermediate | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m05-build-tools:-maven-and-gradle | advanced | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m06-spring-boot-foundations | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m07-rest-apis-and-validation | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m08-persistence-with-jpa | advanced | 137 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m09-security-and-configuration | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| java-zero-hero-m10-production-deployment-and-troubleshootin | advanced | 137 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m01-syntax-types-and-variables | beginner | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m02-functions-scope-and-closures | beginner | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m03-objects-arrays-and-prototypes | intermediate | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m04-async:-promises-and-async-await | intermediate | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m05-modules-esm-and-bundlers | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m06-dom-manipulation-and-events | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m07-fetch-api-and-http-clients | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m08-testing-with-vitest-jest | advanced | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m09-security-xss-cors-csp | advanced | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| javascript-language-zero-hero-m10-enterprise-js-codebases | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| jenkins-cicd-zero-hero-m01-controller-and-agent-model | beginner | 131 | quiz of its own |
| jenkins-cicd-zero-hero-m04-credentials-and-secrets | intermediate | 124 | quiz of its own |
| jenkins-cicd-zero-hero-m07-quality-gates-and-artifacts | advanced | 121 | quiz of its own |
| loki-logging-zero-hero-m01-loki-architecture-and-labels | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m02-promtail-and-log-shipping | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m03-logql-queries | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m04-retention-and-compaction | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m05-multi-tenant-isolation | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m06-alerting-from-logs | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m07-grafana-integration | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m08-performance-tuning | advanced | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m09-security-and-access-control | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| loki-logging-zero-hero-m10-enterprise-log-platforms | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m01-documents-and-collections | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m02-indexes-and-aggregation | beginner | 115 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m03-replication-sets | intermediate | 106 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m04-sharding-topology | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m05-backup-and-restore | advanced | 106 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m06-security-and-tls | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m07-performance-tuning | advanced | 115 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m08-change-streams | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m09-atlas-vs-self-hosted | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mongodb-dba-zero-hero-m10-enterprise-dba-operations | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| mysql-dba-zero-hero-m01-installation-and-mysql-client | beginner | 121 | quiz of its own |
| mysql-dba-zero-hero-m02-schemas-engines-and-charset | beginner | 111 | quiz of its own |
| mysql-dba-zero-hero-m03-indexes-and-query-optimization | intermediate | 216 | quiz of its own |
| mysql-dba-zero-hero-m04-replication:-async-and-semi-sync | intermediate | 417 | quiz of its own |
| mysql-dba-zero-hero-m07-innodb-tuning-and-buffer-pool | advanced | 164 | quiz of its own |
| mysql-dba-zero-hero-m08-proxysql-and-connection-routing | advanced | 96 | quiz of its own |
| mysql-dba-zero-hero-m10-galera---group-replication-intro | advanced | 443 | quiz of its own |
| nextjs-fullstack-zero-hero-m01-app-router-and-pages | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m02-server-vs-client-components | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m03-data-fetching-and-caching | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m04-api-routes-and-middleware | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m05-authentication-patterns | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m06-deployment-and-edge | advanced | 112 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m07-seo-and-performance | advanced | 115 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m08-testing-and-ci | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nextjs-fullstack-zero-hero-m09-observability | advanced | 70 | why, diagram of its own, example of its own, failures, quiz of its own |
| nextjs-fullstack-zero-hero-m10-enterprise-next.js-platforms | advanced | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nginx-loadbalancing-zero-hero-m01-nginx-architecture-and-events-model | beginner | 141 | quiz of its own |
| nginx-loadbalancing-zero-hero-m03-tls-termination-and-http-2 | intermediate | 123 | quiz of its own |
| nginx-loadbalancing-zero-hero-m06-caching-and-compression | advanced | 108 | quiz of its own |
| nginx-loadbalancing-zero-hero-m07-websocket-and-sticky-sessions | advanced | 119 | quiz of its own |
| nginx-loadbalancing-zero-hero-m09-observability-and-access-log-analytics | advanced | 124 | quiz of its own |
| nodejs-express-zero-hero-m01-event-loop-and-modules | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m02-express-routing | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m03-middleware-patterns | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m04-error-handling | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m05-authentication-jwt | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m06-database-drivers | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m07-testing-with-jest | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m08-performance-profiling | advanced | 140 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m09-security-best-practices | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-express-zero-hero-m10-enterprise-node-services | advanced | 139 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m01-node-runtime-and-npm | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m02-modules-esm-and-package.json | beginner | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m03-http-servers-and-express | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m04-async-patterns-and-error-handling | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m05-file-i-o-and-streams | advanced | 8 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m06-testing-with-jest | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m07-environment-and-configuration | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m08-security-middleware | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m09-performance-and-clustering | advanced | 112 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| nodejs-zero-hero-m10-production-deployment | advanced | 109 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m01-openshift-architecture | beginner | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m02-projects-routes-and-s2i | beginner | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m03-operators-and-olm | intermediate | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m04-security-context-constraints | intermediate | 161 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m05-networking-and-sdn | advanced | 264 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m06-storage-and-csi | advanced | 245 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m07-monitoring-stack | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m08-upgrades-and-disconnected | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m09-multi-cluster-management | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| openshift-platform-zero-hero-m10-enterprise-openshift-ops | advanced | 27 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m01-packer-workflow-and-builders | beginner | 188 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m02-provisioners-and-templates | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m03-multi-cloud-amis | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m04-golden-image-pipelines | intermediate | 135 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m05-testing-and-validation | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m06-secrets-and-variables | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m07-ci-cd-integration | advanced | 34 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m08-versioning-and-promotion | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m09-security-hardening | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| packer-images-zero-hero-m10-enterprise-image-factories | advanced | 135 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| peoplesoft-zero-hero-m03-domain-configuration | intermediate | 141 | quiz of its own |
| peoplesoft-zero-hero-m05-security-roles-and-sign-on | advanced | 145 | quiz of its own |
| peoplesoft-zero-hero-m06-batch-jobs-and-process-monitor | advanced | 164 | quiz of its own |
| peoplesoft-zero-hero-m08-performance-and-caching | advanced | 269 | quiz of its own |
| peoplesoft-zero-hero-m09-migration-and-cloning | advanced | 189 | quiz of its own |
| podman-containers-zero-hero-m01-oci-images-and-registries | beginner | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m02-podman-rootless-containers | beginner | 210 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m03-pods-systemd-units-and-quadlet | intermediate | 259 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m04-containerd-architecture | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m05-cri-and-kubernetes-runtime | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m06-networking-and-volumes | advanced | 258 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m07-security-profiles-and-seccomp | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m08-image-signing-and-sbom | advanced | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m09-migration-from-docker | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| podman-containers-zero-hero-m10-enterprise-container-hosts | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| postgresql-dba-zero-hero-m01-installation-and-psql-essentials | beginner | 140 | quiz of its own |
| postgresql-dba-zero-hero-m03-indexes-and-explain-plans | intermediate | 380 | quiz of its own |
| postgresql-dba-zero-hero-m04-transactions-mvcc-and-locks | intermediate | 212 | quiz of its own |
| postgresql-dba-zero-hero-m07-connection-pooling-and-pgbouncer | advanced | 330 | quiz of its own |
| postgresql-dba-zero-hero-m08-vacuum-bloat-and-autovacuum-tuning | advanced | 334 | quiz of its own |
| postgresql-dba-zero-hero-m10-high-availability-patroni-patterns | advanced | 136 | quiz of its own |
| prometheus-grafana-zero-hero-m01-metrics-model-and-promql-basics | beginner | 75 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m02-exporters-and-service-discovery | beginner | 260 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m03-recording-rules-and-alerting | intermediate | 178 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m04-grafana-dashboards-and-variables | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m05-alertmanager-routing | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m06-slos-and-error-budgets | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m07-long-term-storage-and-federation | advanced | 243 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m08-kubernetes-monitoring-stack | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m09-incident-response-from-alerts | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prometheus-grafana-zero-hero-m10-enterprise-observability-design | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| prompt-engineering-zero-hero-m02-zero-shot-and-few-shot-prompting | beginner | 107 | quiz of its own |
| prompt-engineering-zero-hero-m05-structured-output-and-json-mode | advanced | 79 | quiz of its own |
| prompt-engineering-zero-hero-m07-tool-use-and-function-calling | advanced | 120 | quiz of its own |
| prompt-engineering-zero-hero-m09-cost-latency-and-safety | advanced | 120 | quiz of its own |
| prompt-engineering-zero-hero-m10-production-prompt-operations | advanced | 95 | quiz of its own |
| pulumi-iac-zero-hero-m01-pulumi-projects-and-stacks | beginner | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m02-python-ts-resource-definitions | beginner | 33 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m03-state-and-backends | intermediate | 142 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m04-components-and-modules | intermediate | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m05-policy-and-testing | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m06-ci-cd-integration | advanced | 32 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m07-secrets-management | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m08-multi-cloud-patterns | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m09-drift-and-refresh | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| pulumi-iac-zero-hero-m10-enterprise-iac-platforms | advanced | 26 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m01-components-and-jsx | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m02-props-state-and-hooks | beginner | 211 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m03-context-and-composition | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m04-routing-and-data-fetching | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m05-forms-and-validation | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m06-testing-with-rtl | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m07-performance-optimization | advanced | 111 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m08-accessibility | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m09-security-xss-csp | advanced | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| react-frontend-zero-hero-m10-enterprise-design-systems | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m01-data-structures-and-key-design | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m02-ttl-eviction-and-memory-policies | beginner | 66 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m03-pub-sub-and-streams | intermediate | 35 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m04-persistence:-rdb-vs-aof | intermediate | 150 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m05-replication-and-read-replicas | advanced | 136 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m06-redis-sentinel-failover | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m07-redis-cluster-sharding | advanced | 164 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m08-caching-patterns-for-web-apps | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m09-rate-limiting-and-session-stores | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| redis-caching-zero-hero-m10-production-monitoring-and-slowlog | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| security-engineering-zero-hero-m02-identity-mfa-and-sso-patterns | beginner | 138 | quiz of its own |
| security-engineering-zero-hero-m06-siem-detection-and-incident-response | advanced | 134 | quiz of its own |
| security-engineering-zero-hero-m07-waf-ddos-and-edge-protection | advanced | 140 | quiz of its own |
| security-engineering-zero-hero-m08-compliance-frameworks-soc2-iso | advanced | 164 | quiz of its own |
| siem-engineering-zero-hero-m01-log-ingestion-pipelines | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m02-normalization-and-parsing | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m03-correlation-rules | intermediate | 0 | why, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m04-mitre-attandck-mapping | intermediate | 7 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m05-use-cases-and-detection-engineering | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m06-false-positive-tuning | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m07-soar-automation | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m08-retention-and-compliance | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m09-high-volume-scaling | advanced | 110 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| siem-engineering-zero-hero-m10-enterprise-siem-architecture | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| soc-operations-zero-hero-m01-soc-tiers-and-workflows | beginner | 193 | quiz of its own |
| soc-operations-zero-hero-m04-threat-intelligence-feeds | intermediate | 145 | quiz of its own |
| soc-operations-zero-hero-m05-edr-and-network-detection | advanced | 258 | quiz of its own |
| soc-operations-zero-hero-m06-phishing-analysis | advanced | 145 | quiz of its own |
| soc-operations-zero-hero-m07-escalation-and-comms | advanced | 136 | quiz of its own |
| soc-operations-zero-hero-m09-purple-team-exercises | advanced | 150 | quiz of its own |
| sqlite-embedded-zero-hero-m01-embedded-database-fundamentals | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m02-schema-design-and-constraints | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m03-wal-mode-and-concurrency | intermediate | 54 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m04-indexes-and-query-plans | intermediate | 226 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m05-backup-and-migration | advanced | 227 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m06-application-integration | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m07-performance-tuning | advanced | 116 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m08-security-and-encryption | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m09-testing-and-ci-patterns | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| sqlite-embedded-zero-hero-m10-enterprise-edge-deployments | advanced | 235 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m01-tracing-fundamentals | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m02-tempo-architecture | beginner | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m03-opentelemetry-instrumentation | intermediate | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m04-trace-ingestion-and-storage | intermediate | 138 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m05-traceql-queries | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m06-grafana-correlation | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m07-sampling-strategies | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m08-performance-at-scale | advanced | 141 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m09-security-and-pii | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| tempo-tracing-zero-hero-m10-enterprise-apm-design | advanced | 28 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m01-types-and-interfaces | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m02-generics-and-utility-types | beginner | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m03-modules-and-tooling | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m04-strict-mode-and-linting | intermediate | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m05-async-patterns | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m06-testing-with-vitest | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m07-node.js-integration | advanced | 6 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m08-react-+-typescript | advanced | 6 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m09-api-client-patterns | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
| typescript-zero-hero-m10-enterprise-ts-monorepos | advanced | 0 | why, diagram of its own, example of its own, failures, use at work, quiz of its own |
