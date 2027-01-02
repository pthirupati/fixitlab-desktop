"""Per-step outcomes for guided steps that only repeated their title: what that task's grader reads.

Keyed by lab slug, then by the step's grader task id.  Each sentence states only what the grader checks; a value is
quoted only when the lab's own ticket or step already names it.  A step without an entry stays hidden in the guide.
"""

OUTCOMES = {
    'ai-kubeflow-pipeline-run': {
        't1': '`kfp component show` shows for train: gpu-limit 1, memory-gb at least 32.',
        't2': '`kfp component show` shows for train: cache false.',
    },
    'ai-lustre-stripe-ost': {
        't2': '`lfs getstripe` shows for /scratch/train: stripe-count at least 4, stripe-size-mb at least 4.',
        't3': '`ior-read` succeeds and answers "IOR read 18 GB/s across 4 OSTs".',
    },
    'ai-ray-cluster-pending': {
        't1': '`ray job info` shows for tune-llm: num-gpus 1.',
        't2': 'The check reads replicas and max-replicas of gpu-workers, as `ray group show` shows it.',
        't3': '`ray job submit` succeeds and answers "ray status: 2 GPU workers; job tune-llm SUCCEEDED".',
    },
    'ai-weka-client-and-drive': {
        't2': '`weka local ps` shows for gpu-node-01: mode DPDK, cores at least 2.',
        't3': '`fio-weka` succeeds and answers "fio: 41 GB/s, 90us latency; datasets 60% used".',
    },
    'amd-gpu-operator-deviceconfig': {
        't1': '`kubectl get node-labels` shows for gpu-worker-01: amd-gpu-label true.',
        't2': '`kubectl get deviceconfig` shows for default: device-plugin true.',
        't3': '`kubectl describe pod` succeeds and answers "kubectl get pod rocm-train: Running on gpu-worker-01".',
    },
    'amd-sriov-virtual-function': {
        't1': '`bios-settings show` shows for host: iommu true, sriov true.',
        't2': '`lsmod-gim` shows for gim: loaded true. `lspci-sriov` shows for 0000:c1:00.0: num-vfs 1.',
        't3': '`guest-amd-smi` succeeds and answers "guest ml-vm-01: amd-smi list shows one GPU (VF)".',
    },
    'aws-backup-vault-lock': {
        't1': 'The check reads resource-tag of prod-db, as `aws backup list-backup-selections` shows it.',
        't2': '`aws backup list-backup-vaults` shows for prod-vault: lock true, min-retention-days at least 35.',
        't3': '`aws backup list-backup-plans` shows for daily: delete-after-days at least 35, copy-to dr-vault.',
        't4': '`aws backup start-restore-testing` succeeds and answers "restore testing: latest recovery point of orders-db restored in us-east-1".',
    },
    'aws-bedrock-model-access': {
        't1': '`aws bedrock list-model-access` shows for anthropic.claude-haiku: status GRANTED.',
        't2': 'The check reads actions of support-bot, as `aws iam get-role-policy` shows it.',
        't3': '`aws bedrock-runtime invoke-model` succeeds and answers "200 OK; card number in the reply is masked".',
    },
    'aws-control-tower-drift': {
        't1': '`aws controltower list-accounts` shows for payments-dr: ou Workloads.',
        't2': '`aws controltower list-accounts` shows for payments-dr: enrollment Enrolled.',
        't3': '`aws controltower get-drift` succeeds and answers "landing zone: no drift".',
    },
    'aws-eks-pod-identity-missing': {
        't1': '`aws eks list-addons` shows for eks-pod-identity-agent: status ACTIVE.',
        't3': '`kubectl logs deploy/billing-worker` succeeds and answers "billing-worker: ReceiveMessage from billing-events succeeded".',
    },
    'aws-irsa-trust-subject': {
        't1': 'The check reads trusted-subject of orders-s3, as `aws iam get-role` shows it.',
        't2': 'The check reads role-arn of orders/orders-api, as `kubectl get serviceaccounts` shows it.',
        't3': '`kubectl logs deploy/orders-api` succeeds and answers "orders-api: ListObjectsV2 on fixitlab-orders-invoices succeeded".',
    },
    'aws-privatelink-endpoint': {
        't1': 'The check reads state of vpce-pay, as `aws ec2 describe-vpc-endpoints` shows it.',
        't2': '`aws ec2 describe-vpc-endpoints` shows for vpce-pay: private-dns true.',
        't3': '`curl-payments` succeeds and answers "HTTP/1.1 200 OK via vpce-pay".',
    },
    'aws-s3-object-lock-lifecycle': {
        't1': '`aws s3api get-object-lock-configuration` shows for fixitlab-audit-logs: lock-mode COMPLIANCE, lock-days at least 365.',
        't2': 'The check reads transition-days and transition-class of logs, as `aws s3api get-bucket-lifecycle-configuration` shows it.',
        't3': '`aws s3api get-bucket-lifecycle-configuration` shows for logs: expire-days at least 365.',
    },
    'aws-s3-replication-stalled': {
        't1': '`aws s3api get-bucket-versioning` shows for fixitlab-invoices-dr: versioning Enabled.',
        't2': '`aws s3api get-bucket-replication` shows for dr-copy: status Enabled, prefix -.',
        't3': '`aws s3api head-object-dr` succeeds and answers "head-object invoices/2026/12/INV-9912.pdf in fixitlab-invoices-dr: ReplicationStatus REPLICA".',
    },
    'aws-sagemaker-endpoint-failed': {
        't2': '`aws sagemaker describe-endpoint` shows for churn-prod: status InService.',
        't3': '`aws sagemaker-runtime invoke-endpoint` succeeds and answers "invoke-endpoint: 200 {"churn": 0.18} p99 84 ms".',
    },
    'aws-scp-region-deny': {
        't1': '`aws organizations describe-policy` shows for deny-regions: allowed-regions including eu-central-1.',
        't3': '`aws organizations simulate-deploy` succeeds and answers "terraform apply: 3 added in eu-central-1".',
    },
    'aws-security-hub-critical-finding': {
        't1': 'The check reads status and standards of ap-south-1, as `aws securityhub describe-hub` shows it.',
        't3': '`aws securityhub get-score` succeeds and answers "security score 100%: no critical findings".',
    },
    'aws-xray-no-traces': {
        't1': '`aws lambda get-function-configuration` shows for checkout: tracing Active.',
        't2': 'The check reads role-actions of checkout, as `aws lambda get-function-configuration` shows it.',
        't3': '`aws xray get-trace-summaries` succeeds and answers "trace 1-65f: api-gateway -> checkout -> orders-db (DynamoDB 1.8 s)  << slow segment".',
    },
    'az-aks-pool-and-registry': {
        't1': '`az aks show` shows for aks-shop: acr fixitlabacr.',
        't2': '`az aks nodepool list` shows for userpool: enable-autoscaler true, max-count at least 5.',
        't3': '`az aks check-workload` succeeds and answers "kubectl get pods -n shop: 6/6 Running".',
    },
    'az-appgw-unhealthy-backend': {
        't1': 'The check reads protocol and port and path of probe-api, as `az network application-gateway probe show` shows it.',
        't2': 'The check reads port and trusted-root of api, as `az network application-gateway http-settings show` shows it.',
        't3': '`az network application-gateway show-backend-health` succeeds and answers "backend health: api-prod-01 Healthy".',
    },
    'az-bicep-deployment-denied': {
        't1': 'The check reads location and public-access of prod, as `az bicep show-parameters` shows it.',
        't2': 'The check reads sku of prod, as `az bicep show-parameters` shows it.',
        't3': '`az deployment group what-if` succeeds and answers "what-if: no changes".',
    },
    'az-conditional-access-admin-mfa': {
        't1': 'The check reads exclude-users of require-mfa-admins, as `az ad conditional-access show` shows it.',
        't2': 'The check reads state of require-mfa-admins, as `az ad conditional-access show` shows it.',
        't3': '`az ad conditional-access what-if` succeeds and answers "sign-in (legacy password, admin): blocked pending MFA; break-glass: allowed".',
    },
    'az-container-app-ingress': {
        't1': '`az containerapp show` shows for quote-api: target-port 8080.',
        't2': '`az containerapp show` shows for quote-api: min-replicas at least 1.',
        't3': '`az containerapp logs show` succeeds and answers "GET /quote: 200 in 120 ms".',
    },
    'az-cosmos-throttled': {
        't1': '`az cosmosdb sql container show` shows for carts: autoscale true, max-throughput at least 4000.',
        't2': '`az cosmosdb sql container show` shows for carts: consistency Session.',
        't3': '`az cosmosdb metrics` succeeds and answers "last hour: 0 requests rate limited (429)".',
    },
    'az-devops-pipeline-connection': {
        't1': 'The check reads service-connection of shop-cd, as `az pipelines show` shows it.',
        't2': '`az pipelines show` shows for shop-cd: trigger-branch main.',
        't3': '`az pipelines run` succeeds and answers "run 482: waiting for approval, then succeeded".',
    },
    'az-front-door-origins': {
        't3': '`az afd route show` shows for default: waf-mode Prevention.',
        't4': '`az afd check-endpoint` succeeds and answers "GET https://shop.fixitlab.local: 200 from primary; failover probe: 200 from secondary".',
    },
    'az-function-queue-trigger': {
        't1': '`az functionapp show` shows for invoice-processor: queue-setting invoices.',
        't2': 'The check reads identity and roles of invoice-processor, as `az functionapp show` shows it.',
        't3': '`az functionapp logs tail` succeeds and answers "queue length 0; 412 invoices processed".',
    },
    'az-management-group-policy-scope': {
        't1': '`az account list` shows for sub-dev: management-group mg-workloads.',
        't2': '`az policy assignment show` shows for allowed-locations: scope mg-workloads.',
        't3': '`az policy state summarize` succeeds and answers "compliance: new resources outside centralindia are denied in sub-dev".',
    },
    'az-private-endpoint-dns': {
        't1': '`az network private-endpoint show` shows for pe-data: connection Approved.',
        't2': 'The check reads linked-vnets and a-record of privatelink.blob.core.windows.net, as `az network private-dns zone show` shows it.',
        't3': '`az storage account show` shows for fixitlabdata: public-network Disabled.',
        't4': '`az network watcher test-connectivity` succeeds and answers "nslookup fixitlabdata.blob.core.windows.net -> 10.30.9.4 (private); download ok".',
    },
    'az-sql-database-blocked-and-slow': {
        't2': 'The check reads tier of orders, as `az sql db show` shows it.',
        't3': '`az sql db test-connection` succeeds and answers "SELECT 1: ok; DTU 41%".',
    },
    'az-vpn-and-expressroute': {
        't1': '`az network express-route peering show` shows for er-dc1: peering-state Enabled.',
        't2': '`az network vpn-connection show` shows for to-dc1: ike-version IKEv2, shared-key dc1-psk-2027.',
        't3': 'The check reads local-prefixes of to-dc1, as `az network vpn-connection show` shows it.',
        't4': '`az network watcher test-connectivity` succeeds and answers "ping db-prod-01 10.20.30.43 from Azure: 2 ms over ExpressRoute; VPN backup Connected".',
    },
    'bm-cloud-init-not-applied': {
        't1': 'The check reads header of user-data, as `ci-userdata show` shows it.',
        't2': 'The check reads ssh-key and packages of user-data, as `ci-userdata show` shows it.',
        't3': '`cloud-init status` succeeds and answers "cloud-init status: done; ssh ops@gpu-node-09 ok".',
    },
    'bm-ironic-deploy-timeout': {
        't1': '`openstack baremetal port show` shows for compute-07: address 3c:ec:ef:12:07:aa.',
        't2': '`openstack baremetal node show` shows for compute-07: boot-interface ipxe.',
        't3': '`ssh-compute-07` succeeds and answers "compute-07: active; ssh cloud-user ok".',
    },
    'bm-kickstart-data-disk': {
        't1': 'The check reads url of ks.cfg, as `ksedit show` shows it.',
        't2': '`ksedit show` shows for ks.cfg: ignoredisk sda, clearpart sda.',
        't3': '`ksvalidator` succeeds and answers "unattended install finished; data disk sdb intact; host rebooted".',
    },
    'cv-air-gap-pull-copy': {
        't1': '`qcli airgap target` shows for airgap-target: network isolated.',
        't2': '`qcli airgap target` shows for airgap-target: opens-only-during-sync true.',
        't3': '`qoperation airgap verify` succeeds and answers "sync: window opened, data pulled, ports closed".',
    },
    'cv-cleanroom-recovery': {
        't1': 'The check reads point of db-prod-01, as `qcli recovery plan` shows it.',
        't2': 'The check reads network of db-prod-01, as `qcli recovery plan` shows it.',
        't3': '`qoperation recovery start` succeeds and answers "db-prod-01 recovered in the clean room, scan clean, ready to cut over".',
    },
    'cv-hyperscale-node-offline': {
        't1': '`qcli node list` shows for hs-02: maintenance false.',
        't2': '`qcli node list` shows for hs-02: services running, status Online.',
        't3': '`qoperation pool check` succeeds and answers "HyperScale pool healthy: 3/3 nodes".',
    },
    'cv-immutable-copy': {
        't1': 'The check reads worm and retention-days of cloud-secondary, as `qcli copy show` shows it.',
        't2': '`qcli user show` shows for cv-admin: mfa true.',
        't3': '`qoperation copy delete-test` succeeds and answers "delete test: refused by object lock and multi-person authorisation".',
    },
    'cv-intellisnap-array-snapshot': {
        't1': '`qcli array list` shows for netapp-01: registered true.',
        't2': '`qcli subclient properties` shows for finance-vmfs: intellisnap true, snap-engine NetApp.',
        't3': '`qoperation backup` succeeds and answers "job 9120: snapshot 14 s, backup copy running from the array snapshot".',
    },
    'cv-metallic-microsoft-365': {
        't1': '`qcli saas app` shows for m365: consent granted.',
        't2': 'The check reads include of auto-discover, as `qcli saas group` shows it.',
        't3': '`qoperation saas backup` succeeds and answers "job: 412 mailboxes, 412 OneDrives, 38 sites protected".',
    },
    'cv-oracle-archivelog': {
        't1': '`qcli oracle instance` shows for ORCL: archivelog ARCHIVELOG.',
        't2': '`qcli oracle instance` shows for ORCL: rman-tag commvault.',
    },
    'cv-sap-hana-backint': {
        't1': '`qcli saphana instance` shows for HDB: backint configured.',
        't2': '`qcli saphana instance` shows for HDB: hdbuserstore-key CVBACKUP.',
    },
    'cv-sqlserver-agent-logs': {
        't2': '`qcli sqlserver instance` shows for finance: app-aware true.',
        't3': 'The check reads log-used-pct of finance, as `qcli sqlserver instance` shows it.',
    },
    'cv-synthetic-full-schedule': {
        't1': '`qcli schedule show` shows for files: synthetic-full weekly.',
        't2': 'The check reads retention-cycles of gold, as `qcli plan show` shows it.',
        't3': '`qoperation schedule preview` succeeds and answers "week modelled: client read only changed files; restore chain = 1 synthetic full + at most 6 incrementals".',
    },
    'dell-avamar-capacity-readonly': {
        't1': '`mccli client show` shows for api-prod-01: retention-days 60.',
        't2': '`avmaint nodelist` shows for utility: capacity-pct less than 80.',
        't3': '`mccli client backup` succeeds and answers "backup of api-prod-01 completed".',
    },
    'dell-datadomain-ddboost': {
        't1': '`dd ddboost status` shows for ddboost: status enabled.',
        't2': 'The check reads user and client-access of nw-boost, as `dd ddboost storage-unit show` shows it.',
        't3': '`dd-backup-test` succeeds and answers "backup via DD Boost: completed, dedup 18.4x".',
    },
    'dell-ecs-bucket-quota': {
        't1': 'The check reads quota-gb of app-archive, as `ecscli bucket info` shows it.',
        't2': '`ecscli bucket info` shows for app-archive: retention-days 365.',
        't3': '`ecs-s3-test` succeeds and answers "S3 PUT to app-archive: 200; delete within retention: 409".',
    },
    'dell-networker-client-not-saved': {
        't1': '`nsradmin print clients` shows for db-prod-01: scheduled true, group Gold.',
        't2': '`nsradmin print clients` shows for db-prod-01: saveset All.',
        't3': '`nsrworkflow start Gold` succeeds and answers "savegrp Gold: db-prod-01 succeeded".',
    },
    'dell-powerflex-sds-rebuild': {
        't1': '`scli --query_all_sds` shows for sds-3: ip 192.168.20.13.',
        't2': '`scli --query_storage_pool` shows for flex-pool: rebuild-limit-mbps at least 200.',
        't3': '`scli --query_protection` succeeds and answers "PowerFlex: fully protected, 0 GB degraded".',
    },
    'dell-powerscale-quota-export': {
        't1': 'The check reads hard-gb of /ifs/research, as `isi quota quotas list` shows it.',
        't2': 'The check reads clients of research, as `isi nfs exports list` shows it.',
        't3': '`isi-write-test` succeeds and answers "write test from api-prod-01: ok (protection +2d:1n)".',
    },
    'dell-recoverpoint-journal': {
        't1': '`rpcli get_group_settings` shows for erp-cg: journal-gb at least 500.',
        't2': '`rpcli get_group_settings` shows for erp-cg: rpo-seconds at most 30.',
        't3': '`rpcli get_group_statistics` succeeds and answers "consistency group Active; 72 h protection window; lag 4 s".',
    },
    'dell-unity-lun-access': {
        't1': 'The check reads initiator of db-prod-01, as `uemcli host list` shows it.',
        't2': 'The check reads lun-access of db-prod-01, as `uemcli host list` shows it.',
        't3': '`uemcli host rescan` succeeds and answers "db-prod-01: multipath -ll shows sql-data, 4 paths active".',
    },
    'dell-vplex-detached-leg': {
        't1': '`vplexcli ll wan` shows for wan-link: up true.',
        't2': '`vplexcli ll virtual-volumes` shows for dd-prod-01: winner cluster-1.',
        't3': '`vplexcli health-check` succeeds and answers "distributed volume healthy; both legs in sync".',
    },
    'dock-bind-mount-shadows-code': {
        'diagnose': 'You have read `docker logs site`.',
        'running': '`docker ps` shows `site` up with its code visible.',
        'serving': 'http://localhost:8000 returns status 200 and /srv/site-conf is still mounted read-only at /etc/site.',
        'visible': 'Inside `site`, the file /app/server.py exists.',
    },
    'dock-build-arg-vs-env': {
        'diagnose': "You have looked at the container's logs or inspected it or its image.",
        'dockerfile': 'The Dockerfile keeps `ARG APP_VERSION` and a later `ENV` line sets APP_VERSION from it.',
        'image': 'An `acme/releaseinfo` image has APP_VERSION=2.4.1 in its environment.',
        'running': '`releaseinfo` is up with APP_VERSION coming from the image, not from `-e`.',
        'serving': 'http://localhost:8083/version returns status 200.',
    },
    'dock-build-multistage-bloat': {
        'diagnose': 'You have run `docker images`, `docker history` or `docker system df`.',
        'dockerfile': 'The Dockerfile has at least two FROM stages, a `RUN go build` and a `COPY --from`.',
        'running': '`ledger-api` is up from the small image with container port 8090 published.',
        'serving': 'http://localhost:8090/health returns status 200.',
        'small': 'A new image of at most 60 MB exists with no Go toolchain or .go files, and its process starts.',
    },
    'dock-build-platform-mismatch': {
        'diagnose': "You have looked at the container's logs or inspected it or its image.",
        'dockerfile': 'No FROM line in the Dockerfile pins `--platform=linux/arm64`.',
        'image': 'An `acme/pricing` tag other than 1.2 exists with architecture amd64.',
        'running': '`pricing` is up from the rebuilt image.',
        'serving': 'http://localhost:8085 returns status 200.',
    },
    'dock-compose-db-exposed-internal': {
        'diagnose': 'You have checked exposure with `ss`, `docker port`, `docker compose config` or `curl`.',
        'isolation': '`api` connects to `db:5432`, `web` cannot resolve `db`, and port 5432 is refused on the host.',
        'serving': 'http://localhost:8080 returns status 200.',
        'unpublish': 'The `db` service in docker-compose.yml lists no published ports.',
        'up': 'All three containers are up and the running `db` publishes no port.',
    },
    'dock-compose-depends-on-ordering': {
        'condition': 'In docker-compose.yml, `api` depends on `db` with `condition: service_healthy`.',
        'diagnose': 'You have read the logs of `api`, for example with `docker compose logs api`.',
        'healthcheck': 'The `db` service in docker-compose.yml declares a healthcheck test.',
        'running': 'Both containers were recreated after your edit, are up, and `api` started after `db` was ready with no restarts.',
        'serving': 'http://localhost:8080/health returns status 200 from that clean start.',
    },
    'dock-compose-env-interpolation': {
        'api': '`api` is created and stays up.',
        'db': '`db` is up and its environment has a non-empty POSTGRES_PASSWORD.',
        'interpolation': '`docker compose config` parses the file without any warning.',
        'serving': 'http://localhost:8080/health returns status 200.',
    },
    'dock-compose-healthcheck-wrong-port': {
        'diagnose': 'You have inspected the container or read the Compose status or logs.',
        'port': 'The `api` health check in docker-compose.yml probes port 8093.',
        'serving': 'http://localhost:8080 returns status 200 and `web` still waits for `api` with `service_healthy`.',
        'start-period': 'The `api` health check has a `start_period` of at least 25 seconds.',
        'up': '`docker compose ps` shows `api` healthy and `web` running.',
    },
    'dock-compose-override-surprise': {
        'diagnose': 'You have run `docker compose config`.',
        'merged': '`docker compose config` shows api image 1.9, DEBUG off, no published db port and no development bind mount.',
        'restart': 'The merged configuration gives both `db` and `api` restart policy `unless-stopped`.',
        'running': 'The running `api` is 1.9 with no DEBUG and no bind mount, and both containers are up.',
        'serving': 'http://localhost:8091/health returns status 200.',
    },
    'dock-compose-profiles-missing-worker': {
        'debug': '`debug-shell` still has the `debug` profile, that profile is not enabled for deploys and the container is not running.',
        'diagnose': 'You have run `docker compose config` or `docker compose ps`.',
        'persist': 'A plain `docker compose up -d` now includes `worker`, with no profile flag needed.',
        'stack': '`db`, `api` and `worker` are up and http://localhost:8090/health returns status 200.',
        'worker': '`docker ps` shows `worker` up.',
    },
    'dock-cpu-memory-limits-noisy-neighbor': {
        'cpu': '`batch` still exists with a CPU limit of 1 or less.',
        'diagnose': 'You have run `docker stats`.',
        'host': "The running containers together use no more than 190% of the host's 200% CPU.",
        'memory': '`batch` is up, not OOM-killed, with a memory limit of at most 1 GB.',
        'verify': 'You have run a `docker exec` into `batch` after the limits took effect.',
    },
    'dock-dns-internal-hostname': {
        'diagnose': 'You have looked at `reports` with `docker logs`, `docker inspect` or `docker exec`.',
        'dns': '`reports` is configured with DNS server 10.0.0.2 and has no `--add-host` entry for the ledger host.',
        'kept': '`reports` is still on network `backend`, with REPORT_TZ=Europe/Berlin and port 8095.',
        'resolves': 'ledger.corp.internal resolves inside `reports` and port 8095 answers.',
        'running': '`docker ps` shows `reports` up.',
    },
    'dock-entrypoint-not-executable': {
        'container': 'Container `api` is up from an image other than `acme/api:1.0`.',
        'diagnose': 'You have looked at `api` with `docker inspect` or `docker logs`.',
        'image': 'An `acme/api` tag other than 1.0 exists and its process starts.',
        'serving': 'A GET of http://localhost:8080/health returns status 200 from the running `api`.',
    },
    'dock-healthcheck-unhealthy': {
        'diagnose': 'You have read `docker inspect shop`.',
        'healthy': 'The health check still passes after `shop` has been up for at least 10 seconds of lab time.',
        'probe': '`shop` is up from an image other than `acme/shop:1.4` and its health check command exits 0.',
        'tool': 'An `acme/shop` tag other than 1.4 contains the program its health check runs.',
    },
    'dock-image-layers-cleanup': {
        'base': 'The first FROM line of the Dockerfile names a slim or alpine base.',
        'diagnose': 'You have run `docker history`.',
        'healthy': '`docker ps` shows `catalog-api` healthy and http://localhost:8084/health returns status 200.',
        'running': '`catalog-api` is up from an image other than `acme/catalog-api:3.0`.',
        'size': 'A new image under 200 MB exists.',
    },
    'dock-logging-unbounded-disk': {
        'bounded': '`edge` logs with the `local` driver, or with `json-file` rotating at most 100m per file across at least two files.',
        'diagnose': 'You have measured disk use with `df`, `du` or `docker system df`.',
        'disk': 'The host disk is less than 75% full.',
        'kept': '`edge` still has UPSTREAM, volume edge-cache at /var/cache/edge, port 8443 and restart policy `unless-stopped`.',
        'serving': '`edge` is up and answers on port 8443.',
    },
    'dock-network-dns-isolation': {
        'backend': '`api` is up and a connection from it to `db:5432` succeeds.',
        'diagnose': 'You have read `docker logs api`.',
        'dns': 'From inside `web`, the name `api` resolves.',
        'isolated': 'From `web`, http://api:8080/health returns 200, and `web` and `db` are on no common network.',
    },
    'dock-oom-killed-memory-limit': {
        'budget': 'The neighbouring containers are still up with their original memory limits.',
        'diagnose': 'You have looked at `reports` with `docker inspect`, `docker logs` or `docker stats`.',
        'limit': "`reports` has a memory limit of at least 360 MB that fits on the host beside the other containers' limits.",
        'stable': '`reports` is running, not OOM-killed, and has stayed up for at least 10 seconds of lab time.',
    },
    'dock-port-already-allocated': {
        'diagnose': 'You have looked for the holder of the port with `ss`, `docker ps` or `docker port`.',
        'mapped': '`web` maps a host port other than 8080 to container port 3000, and that port returns status 200.',
        'running': '`docker ps` shows `web` up.',
    },
    'dock-port-published-loopback-only': {
        'admin': '`admin-ui` still answers on localhost:9001 and does not answer on 10.116.0.2.',
        'diagnose': 'You have listed the port bindings with `ss` or `docker port`.',
        'kept': '`reports` still has REPORT_TZ=UTC and restart policy `unless-stopped`.',
        'remote': 'http://10.116.0.2:8096 returns status 200.',
        'reports': '`reports` is up and publishes port 8096 on all interfaces or on 10.116.0.2.',
    },
    'dock-prune-reclaim-disk': {
        'cache': 'The build cache holds no more than 0.5 GB.',
        'diagnose': 'You have run `docker system df`.',
        'disk': 'The host disk is less than 60% full.',
        'garbage': '`docker ps -a` shows no exited or created containers and `docker images` shows no dangling images.',
    },
    'dock-registry-tag-push': {
        'deploy': 'A running container was started from the registry reference of `acme/api:2.0`.',
        'login': 'The client is signed in to the private registry.',
        'push': 'The registry holds tag 2.0 of `acme/api` with the same image id as your local one.',
        'tag': '`docker images` shows the registry repository name on the same image id as `acme/api:2.0`.',
    },
    'dock-restart-policy-daemon-restart': {
        'batch': '`batch` is up with an accepted BATCH_MODE and restart policy `on-failure` with 1 to 5 retries.',
        'diagnose': 'You have looked at `batch` with `docker logs` or `docker inspect`.',
        'queue': '`queue` has restart policy `unless-stopped` or `always`.',
        'revived': 'The Docker daemon has been restarted and `queue` came back without being started by hand.',
        'stable': '`db`, `queue` and `batch` are all up, and `batch` has no more than 5 restarts.',
    },
    'dock-rollback-bad-release': {
        'config': '`orders` has the old environment, network `backend`, volume, port 8094, restart policy, memory limit and tier label.',
        'data': 'The orders log in volume `orders-data` is unchanged.',
        'diagnose': 'You have looked at `orders` with `docker logs` or `docker inspect`.',
        'image': '`orders` is up from image acme/orders:2.0.',
        'serving': 'http://localhost:8094/health returns status 200.',
    },
    'dock-stop-sigterm-shell-form': {
        'back': '`worker` is up again and answers on port 8099.',
        'diagnose': 'You have inspected `worker` or its image, or stopped it and seen exit 137.',
        'dockerfile': 'Every CMD and ENTRYPOINT line in the Dockerfile is written as a JSON array.',
        'graceful': 'The last `docker stop worker` ended within 1 second with exit code 0.',
        'image': 'An `acme/worker` tag other than 1.0 exists with no shell wrapper around its command.',
        'running': '`worker` is up from the new image and does not start through /bin/sh -c.',
    },
    'dock-volume-backup-restore': {
        'archive': '/srv/backups/pgdata.tgz is a tar archive that holds PG_VERSION and the base/ files.',
        'diagnose': 'You have inspected the volume or the `db` container.',
        'old-kept': 'Volume `pgdata` still exists and still holds PG_VERSION.',
        'restored': 'Volume `pgdata-v2` holds every file of `pgdata`, owned by uid 999.',
        'running': '`db` is up with only `pgdata-v2` at its data directory, on port 5432 with its original password.',
        'visible': 'Inside `db`, PG_VERSION in the data directory reads 16.',
    },
    'dock-volume-permission-denied': {
        'diagnose': 'You have looked at `orders` with `docker logs` or `docker inspect`.',
        'owner': "Volume `orders-data` still exists and every file in it is owned by the application user's uid.",
        'persisted': 'orders.db still begins with the original orders and holds a new boot line written by the app.',
        'running': '`orders` is up, runs as a non-root user and mounts volume `orders-data` at /var/lib/orders.',
    },
    'file-server-quota-exceeded': {
        'diagnose': 'You have read the quota or the quota template with the FSRM cmdlets.',
        'exception': "Maya's own quota is a hard limit from 8 to 10 GB.",
        'save': 'At least 0.5 GB is free under her quota.',
    },
    'gcp-artifact-registry-pull': {
        't1': 'The check reads roles of gke-nodes, as `gcloud iam service-accounts describe` shows it.',
        't2': '`gcloud artifacts repositories describe` shows for shop-images: immutable-tags true.',
        't3': '`kubectl get pods` succeeds and answers "kubectl get pods: Running; pull 200".',
    },
    'gcp-bigquery-full-scan': {
        't1': 'The check reads partition-field of sales.events, as `bq show` shows it.',
        't2': '`bq show` shows for sales.events: require-partition-filter true.',
        't3': '`bq query` succeeds and answers "dry run: this query will process 2.1 GB".',
    },
    'gcp-cloud-build-push-denied': {
        't1': '`gcloud builds triggers describe` shows for shop-main: service-account build-sa.',
        't2': 'The check reads roles of build-sa, as `gcloud iam service-accounts describe` shows it.',
        't3': '`gcloud builds submit` succeeds and answers "build 7f3a: SUCCESS, image pushed".',
    },
    'gcp-dataflow-backlog': {
        't1': '`gcloud dataflow jobs describe` shows for clicks-stream: autoscaling true, max-workers at least 8.',
        't2': '`gcloud dataflow jobs describe` shows for clicks-stream: dead-letter true.',
        't3': '`gcloud dataflow metrics list` succeeds and answers "system lag 12 s; backlog draining".',
    },
    'gcp-interconnect-bgp': {
        't1': '`gcloud compute interconnects attachments describe` shows for dc1-vlan-100: admin-enabled true.',
        't2': '`gcloud compute routers describe` shows for cr-dc1: peer-asn 65010.',
        't3': '`gcloud compute routers get-status` succeeds and answers "BGP Established; db-prod-01 10.20.30.43 reachable; on-prem learns 10.40.0.0/16".',
    },
    'gcp-org-policy-constraints': {
        't1': '`gcloud org-policies list` shows for iam.disableServiceAccountKeyCreation: enforced true.',
        't2': '`gcloud org-policies list` shows for compute.vmExternalIpAccess: allowed bastion-01.',
        't3': '`gcloud org-policies analyze` succeeds and answers "bastion-01 created with an external IP; other VMs and new keys are refused".',
    },
    'gcp-shared-vpc-subnet-use': {
        't1': '`gcloud compute shared-vpc list-associated-resources` shows for shop-app: attached-to net-host.',
        't3': 'The check reads source-ranges of allow-lb-health, as `gcloud compute firewall-rules describe` shows it.',
        't4': '`gcloud compute instances create` succeeds and answers "instance create: RUNNING in net-host/app-subnet; health checks HEALTHY".',
    },
    'gcp-spanner-hotspot': {
        't1': 'The check reads primary-key of payments, as `gcloud spanner databases ddl describe` shows it.',
        't2': '`gcloud spanner instances describe` shows for ledger: processing-units at least 2000.',
        't3': '`gcloud spanner operations monitor` succeeds and answers "CPU 45%, p99 commit 12 ms, no hot splits".',
    },
    'gcp-vpc-service-controls': {
        't2': '`gcloud access-context-manager levels describe` shows for corp-vpn: ip-ranges 203.0.113.0/24.',
        't3': '`gsutil cp` succeeds and answers "gsutil cp from the office: ok; from an unknown network: 403 violates VPC Service Controls".',
    },
    'gpu-dgx-nvsm-health': {
        't2': 'The check reads state of nvidia-dcgm, as `dgx-services` shows it. The check reads state of nvsm, as `dgx-services` shows it.',
        't3': '`ipmitool sel` shows for sel: fan-3 cleared.',
        't4': '`dgx-status` succeeds and answers "nvsm show health: Health check summary: Healthy".',
    },
    'gpu-gpudirect-rdma-off': {
        't1': '`lsmod-peermem` shows for nvidia_peermem: loaded true.',
        't2': '`pci-acs show` shows for acs: enabled false.',
        't3': 'The check reads NCCL_IB_DISABLE and NCCL_NET_GDR_LEVEL of env, as `job-env show` shows it.',
        't4': '`nccl-test` succeeds and answers "NCCL INFO Channel 00: via NET/IB/0/GDRDMA; 2-node allreduce 24 GB/s".',
    },
    'gpu-vgpu-guest-unlicensed': {
        't1': 'The check reads graphics-type of esxi-01, as `esxcli graphics host get` shows it.',
        't3': '`guest nvidia-smi` succeeds and answers "nvidia-smi vgpu: 1 vGPU A100-8C; guest licensed, full speed".',
    },
    'lin-iscsi-login-failed': {
        't1': '`iscsi-iname-show` shows for local: name iqn.2027-01.local.fixitlab:db-prod-01.',
        't2': '`iscsiadm -m node` shows for iqn.2027-01.local.fixitlab:netapp-01.lun0: chap-user dbprod, node.startup automatic.',
        't3': '`lsblk-iscsi` succeeds and answers "lsblk: sdb 500G attached (iSCSI); persists across reboot".',
    },
    'lin-tar-backup-verify': {
        't3': '`backup-check` succeeds and answers "restore test: app.conf and secrets.env extracted, permissions kept".',
    },
    'lin-tcpdump-asymmetric-reply': {
        't2': '`ip route show reply-path` shows for reply-path: dev eth0.',
        't3': '`psql-from-api` succeeds and answers "tcpdump: SYN from 10.20.30.42, SYN-ACK leaves eth0, connection established".',
    },
    'ml-hallucination-eval-gate': {
        't1': 'The check reads top-k and temperature of kb-answers, as `rag config show` shows it.',
        't2': '`rag config show` shows for kb-answers: require-citations true, refuse-without-context true.',
        't3': '`eval run` succeeds and answers "eval: groundedness 97.5% on 200 cases; unanswerable questions refused".',
    },
    'ml-lora-finetune-config': {
        't1': 'The check reads method and r of lora, as `finetune config show` shows it.',
        't3': '`finetune train` succeeds and answers "train: finished; eval loss 1.9 -> 0.7; adapter 38 MB".',
    },
    'ml-mlflow-champion-alias': {
        't1': 'The check reads uri of tracking, as `mlflow config show` shows it.',
        't2': '`mlflow models versions` shows for churn/3: alias champion.',
        't3': '`serving-check` succeeds and answers "load_model(\'models:/churn@champion\') -> version 3, AUC 0.91".',
    },
    'ml-quantization-memory-quality': {
        't1': 'The check reads quantization of assistant, as `serve config show` shows it.',
        't2': 'The check reads dtype of assistant, as `serve config show` shows it.',
    },
    'na-flexgroup-inodes': {
        't1': '`volume show` shows for media: style flexgroup.',
        't2': '`volume show` shows for media: constituents at least 8.',
        't3': '`ingest-test` succeeds and answers "ingest: 40k files/s across both nodes; inodes 12%".',
    },
    'na-fpolicy-block-extensions': {
        't3': '`write-test` succeeds and answers "write report.locky: Access denied; write report.docx: ok".',
    },
    'na-metrocluster-switchback': {
        't2': 'The check reads mode of cluster-A, as `metrocluster show` shows it.',
        't3': '`metrocluster check` succeeds and answers "metrocluster check: OK; both sites serving, mirrors in sync".',
    },
    'na-nfsv4-nobody': {
        't1': 'The check reads v4.1 and v4-id-domain of svm-prod, as `vserver nfs show` shows it.',
        't2': 'The check reads protocol and superuser of web-rule, as `vserver export-policy rule show` shows it.',
        't3': '`mount-test` succeeds and answers "web-prod-01: mount -o vers=4.1 ok; files owned by deploy:web".',
    },
    'na-ontap-s3-bucket': {
        't1': '`vserver object-store-server show` shows for svm-prod: enabled true, https true.',
        't2': '`vserver object-store-server user show` shows for report-svc: has-key true.',
        't3': '`s3-test` succeeds and answers "aws s3 cp report.pdf s3://app-reports/ --endpoint https://s3.fixitlab.local: upload ok".',
    },
    'na-snapvault-retention': {
        't1': 'The check reads policy and schedule of svm-dr:vol_db_vault, as `snapmirror show` shows it.',
        't2': '`snapmirror policy show` shows for vault-policy: keep-daily at least 30.',
        't3': '`snapmirror restore-test` succeeds and answers "vault destination holds 30 daily copies; restore of 3-week-old file: ok".',
    },
    'os-barbican-tls-secret': {
        't1': '`openstack secret get` shows for tls-shop: expires 2028-01-01.',
        't3': '`openstack loadbalancer status show` succeeds and answers "listener ACTIVE; openssl s_client shows CN=shop.fixitlab.local".',
    },
    'os-ceph-cinder-backend': {
        't1': '`openstack volume backend show` shows for rbd-1: rbd_pool volumes.',
        't3': '`openstack volume create` succeeds and answers "openstack volume create: available".',
    },
    'os-designate-stale-record': {
        't1': '`openstack zone show` shows for fixitlab.local.: status ACTIVE.',
        't2': '`openstack recordset show` shows for shop.fixitlab.local.: records 172.24.4.150, ttl at most 300.',
        't3': '`dig-shop` succeeds and answers "dig shop.fixitlab.local @ns1: 172.24.4.150".',
    },
    'os-galera-bootstrap': {
        't3': '`keystone-check` succeeds and answers "keystone token issue: ok; cluster size 3, all Synced".',
    },
    'os-ironic-node-not-schedulable': {
        't1': '`openstack baremetal node show` shows for bm-07: bmc-address 10.60.0.57.',
        't2': '`openstack baremetal node show` shows for bm-07: maintenance false, resource-class baremetal-gpu.',
        't3': '`openstack server create` succeeds and answers "openstack server create --flavor bm.gpu: ACTIVE on bm-07".',
    },
    'os-kolla-enable-service': {
        't1': '`kolla-ansible globals show` shows for globals.yml: enable_octavia true, kolla_internal_vip_address 10.50.0.250.',
        't3': '`openstack loadbalancer list` succeeds and answers "octavia containers healthy on all controllers".',
    },
    'os-magnum-cluster-create': {
        't1': 'The check reads keypair of k8s-130, as `openstack coe cluster template show` shows it.',
        't2': '`openstack coe cluster template show` shows for k8s-130: network-driver calico.',
        't3': '`openstack coe cluster health` succeeds and answers "kubectl get nodes: 1 control plane, 3 workers Ready".',
    },
    'os-manila-share-access': {
        't1': '`openstack share show` shows for team-data: size-gb at least 200.',
        't2': '`openstack share access list` shows for team-data: access-to 10.50.1.0/24.',
        't3': '`mount-test` succeeds and answers "web-01: mount ok; write ok".',
    },
    'os-octavia-members-error': {
        't2': '`openstack loadbalancer healthmonitor show` shows for web-hm: url-path /healthz.',
        't3': '`openstack loadbalancer status show` succeeds and answers "members ONLINE; curl VIP: 200".',
    },
    'os-ovn-port-down': {
        't1': '`ovn-nbctl show-port` shows for web-01-port: requested-chassis compute-02.',
        't2': 'The check reads ovn-controller of compute-02, as `ovn-sbctl list-chassis` shows it.',
        't3': '`ping-web-01` succeeds and answers "ping web-01 from web-02: 0% packet loss".',
    },
    'os-rabbitmq-disk-alarm': {
        't1': 'The check reads disk-free-gb of rabbit@ctl-02, as `rabbitmqctl cluster_status` shows it.',
        't2': 'The check reads running and alarm of rabbit@ctl-02, as `rabbitmqctl cluster_status` shows it.',
        't3': '`nova-check` succeeds and answers "openstack compute service list: compute-01 up".',
    },
    'os-swift-quota-ring': {
        't1': 'The check reads quota-gb of AUTH_backup, as `openstack object store account show` shows it.',
        't2': 'The check reads read-acl and versions of backups, as `openstack container show` shows it.',
        't3': '`swift upload-test` succeeds and answers "upload 1.2 TB: ok; restore user can read; replicas 3/3".',
    },
    'print-spooler-crashed': {
        'clear': 'The Print Spooler service is running and job 12 is gone from the queue.',
        'diagnose': 'You have listed the printers or their jobs.',
        'works': 'HR-LaserJet has printed a new job and job 13 is still queued.',
    },
    'rh-flatpak-remote': {
        't1': '`flatpak remotes` shows for flathub: verify true, scope system.',
        't2': '`flatpak list` shows for org.gnome.TextEditor: origin flathub.',
        't3': '`flatpak run org.gnome.TextEditor` succeeds and answers "flatpak run org.gnome.TextEditor: started".',
    },
    'rh-image-builder-blueprint': {
        't2': '`composer-cli blueprints show` shows for web-base: root-login disabled.',
        't3': '`composer-cli compose status` succeeds and answers "image web-base.qcow2 boots: nginx active".',
    },
    'rh-insights-recommendations': {
        't1': '`insights-client --status` shows for insights: registered true.',
        't2': '`insights-client --status` shows for insights: timer enabled.',
        't3': '`insights-client --check-results` succeeds and answers "insights-client: 0 recommendations".',
    },
    'rh-leapp-inhibitors': {
        't3': '`upgrade-check` succeeds and answers "cat /etc/redhat-release: Red Hat Enterprise Linux release 9.4".',
    },
    'rh-nmstate-bond': {
        't1': 'The check reads mode and ports and mtu of bond0, as `nmstatectl show` shows it.',
        't2': '`nmstate-edit show-route` shows for default: next-hop 10.20.0.1.',
        't3': '`nmstatectl verify` succeeds and answers "ping 10.20.0.1: ok; nmstatectl verify: desired state matches".',
    },
    'rh-satellite-content-view': {
        't1': '`hammer content-view info` shows for rhel9-base: version at least 4, promoted including Production.',
        't2': '`hammer host info` shows for web-prod-01: subscribed true, lifecycle Production.',
        't3': '`dnf-updateinfo` succeeds and answers "dnf updateinfo: openssl security errata available and installable".',
    },
    'rh-stratis-pool': {
        't2': '`stratis filesystem list` shows for appfs: pool datapool.',
        't3': '`reboot-check` succeeds and answers "reboot check: /app mounted from stratis datapool/appfs".',
    },
    'rh-system-role-timesync': {
        't1': 'The check reads role of site.yml, as `playbook-show` shows it.',
        't2': '`playbook-show` shows for site.yml: timesync_ntp_servers ntp.fixitlab.local, become true.',
        't3': '`chrony-check` succeeds and answers "ansible web-prod-01,db-prod-01 -a \'chronyc sources\': ntp.fixitlab.local ^*".',
    },
    'rh-vdo-volume': {
        't1': '`lvs` shows for backups: type vdo, virtual-gb 3000.',
        't2': '`lvs` shows for backups: compression true, deduplication true.',
        't3': '`vdostats` succeeds and answers "vdostats: 74% space saving; df shows 3.0T".',
    },
    'vm-all-paths-down': {
        't2': 'The check reads psp of naa.600a098077, as `esxcli storage core device list` shows it.',
        't3': '`govc datastore.check` succeeds and answers "2/2 paths active, round robin; HA will restart VMs on APD".',
    },
    'vm-aria-operations-blind': {
        't1': '`aria adapter show` shows for vcenter-adapter: credential current, collecting true.',
        't2': '`aria alert show` shows for datastore-capacity: enabled true, threshold-pct 85.',
        't3': '`aria health` succeeds and answers "Aria Operations: metrics 30 s old; alert fired for datastore-ssd-01 at 88%".',
    },
    'vm-esxtop-cpu-ready': {
        't3': '`esxtop-cpu` succeeds and answers "esxtop: db-prod-01 %RDY 2.1, %CSTP 0.3".',
    },
    'vm-fault-tolerance-enable': {
        't1': '`govc cluster.info` shows for prod: ha true.',
        't2': '`esxcli network ip interface get` shows for vmk2: ft-logging true.',
        't3': '`govc vm.ft.status` succeeds and answers "db-prod-01: Fault Tolerance Protected; secondary on esxi-02".',
    },
    'tf-test-assertions': {
        'versioning': '`terraform test` passes the assertion that the bucket versioning status is Enabled.',
        'owner': 'The check reads the owner tag of aws_s3_bucket.this, which must be payments.',
        'covered': '`terraform test` passes, and fails when the owner tag is changed to another value.',
    },
    'vm-host-profile-drift': {
        'profile': 'The check reads the NTP servers and SSH service stored in prod-profile.',
        'host': 'The check reads the NTP servers and SSH service of esxi-02, as its Configure tab shows them.',
        'check': 'Check compliance reports esxi-01 and esxi-02 as compliant with prod-profile.',
    },
    'vm-lifecycle-manager-image': {
        't1': 'The check reads vendor-addon of prod-cluster, as `vlcm image get` shows it.',
        't3': '`vlcm compliance` succeeds and answers "cluster image compliance: 2/2 hosts compliant".',
    },
    'vm-permanent-device-loss': {
        't2': '`govc datastore.info` shows for ds-archive: mounted true, backing naa.new02.',
        't3': '`govc datastore.check` succeeds and answers "ds-archive mounted on the replacement device; archive-01 running".',
    },
    'vm-syslog-not-forwarded': {
        't1': 'The check reads logdir of esxi-01, as `esxcli system syslog config get` shows it.',
        't2': 'The check reads loghost of esxi-01, as `esxcli system syslog config get` shows it.',
        't3': '`esxcli system syslog mark` succeeds and answers "monitor-prod-01 receives esxi-01 messages; logs persist across reboot".',
    },
    'vm-tanzu-namespace-limits': {
        't1': 'The check reads storage-policies of payments, as `govc namespace.info` shows it.',
        't2': '`govc namespace.info` shows for payments: memory-limit-gb at least 64.',
        't3': '`kubectl describe tkc` succeeds and answers "kubectl get tkc: pay-cluster Running, 3 workers Ready".',
    },
    'vm-vmfs-snapshot-volume': {
        't1': '`esxcli storage vmfs snapshot list` shows for datastore-ssd-02: mounted true.',
        't2': '`esxcli storage vmfs snapshot list` shows for datastore-ssd-02: uuid original.',
        't3': '`govc datastore.check` succeeds and answers "datastore-ssd-02 mounted, 4096 GB, VMs registered".',
    },
    'vm-vvols-vasa-offline': {
        't1': 'The check reads certificate of netapp-vasa, as `govc vasa.provider.ls` shows it.',
        't2': '`govc vasa.provider.ls` shows for netapp-vasa: status online. `govc datastore.info` shows for vvol-ds01: accessible true.',
        't3': '`govc datastore.check` succeeds and answers "vvol-ds01 accessible; VM home vVols created with policy gold-vvol".',
    },
    'win-ad-replication-dns-locator': {
        'diagnose': 'You have run `repadmin /replsummary` or `repadmin /showrepl`.',
        'locator': "The _msdcs zone holds DC01's GUID CNAME record, pointing at DC01.",
        'sync': 'A `repadmin /syncall` has completed successfully.',
        'verify': 'A `repadmin /replsummary` run after the sync reports success.',
    },
    'win-ad-stale-computers': {
        'audit': 'You have searched for inactive computer accounts with `Search-ADAccount`.',
        'disable': 'The five decommissioned computer accounts are disabled.',
        'move': 'Those accounts sit in OU=Disabled Computers.',
        'verify': 'You have run the inactive-accounts search again after your last change.',
    },
    'win-bitlocker-key-escrow': {
        'diagnose': "You have checked the volume's BitLocker status.",
        'escrow': 'Active Directory holds the recovery password protector for WS-ENG-04.',
        'resume': 'BitLocker protection is On and the volume is fully encrypted.',
    },
    'win-cert-expired-iis': {
        'diagnose': "You have listed the machine certificates and the site's bindings.",
        'verify': 'https://portal.corp.fixitlab.local/ returns 200 and you have requested it yourself.',
    },
    'win-dhcp-options-client': {
        'diagnose': 'You have read the scope options and run `ipconfig /all` on WS-ENG-04.',
        'options': 'The scope hands out router 10.0.2.1, both domain controllers as DNS servers and domain corp.fixitlab.local.',
        'renew': "WS-ENG-04's lease shows gateway 10.0.2.1 and both domain controllers as DNS servers.",
        'verify': 'You have run `ipconfig /all` on WS-ENG-04 after it renewed.',
    },
    'win-dns-forwarder-recursion': {
        'diagnose': "You have read the DNS server's forwarders or recursion setting.",
        'forwarders': 'At least one forwarder is configured and every configured forwarder answers.',
        'recursion': 'Recursion is enabled on the DNS server.',
        'verify': 'You have resolved both www.contoso.com and dc01.corp.fixitlab.local to addresses.',
    },
    'win-fsmo-transfer-before-demotion': {
        'audit': 'You have queried the role holders, for example with `netdom query fsmo`.',
        'time': 'DC02 uses NTP from pool.ntp.org and is flagged as a reliable time source.',
        'transfer': 'All five FSMO roles are held by DC02.',
        'verify': 'You have queried the role holders again after the move, DC02 has run a resync and DC01 follows the domain hierarchy.',
    },
    'win-hyperv-vm-wont-start': {
        'diagnose': 'You have inspected the VM with the Hyper-V cmdlets.',
        'disk': "The VM's virtual disk path points at a file that exists on HV01.",
        'net_mem': "The VM's adapter and memory settings fit the host: an existing virtual switch and enough memory.",
        'running': 'app-web-03 is in state Running.',
    },
    'win-iis-apppool-identity': {
        'credential': "The password stored on the application pool matches the account's current password.",
        'diagnose': 'You have queried the state of PortalPool.',
        'password': 'svc-portal has a new password that has not expired.',
        'running': 'The pool is Started and http://portal.corp.fixitlab.local/ returns 200.',
    },
    'win-local-admin-sprawl': {
        'audit': 'You have listed the members of the local Administrators group.',
        'members': 'Administrators holds exactly the authorised principals.',
        'tempadmin': 'The account tempadmin still exists and is disabled.',
        'verify': 'You have listed the Administrators group again after your last change.',
    },
    'win-nested-group-access': {
        'diagnose': "You have read the folder's ACL and listed the members of DL-Finance-Reports-RW.",
        'nest': 'The user tfox has Modify on the FinReports share.',
        'verify': 'You have listed the group recursively after the change, analysts have access and interns do not.',
    },
    'win-rdp-user-not-allowed': {
        'diagnose': 'You have listed Remote Desktop Users or read the failed-logon events.',
        'grant': 'The Remote Desktop Users group gives Maya remote logon.',
        'verify': 'You have listed Remote Desktop Users again after adding the member.',
    },
    'win-scheduled-task-not-running': {
        'action': "The task's single action is powershell.exe running the backup script from its real path.",
        'diagnose': 'You have read the scheduled task before changing it.',
        'ran': 'The task has run with last result 0 and D:\\Backups\\nightly.log exists.',
        'trigger': 'The task has an enabled daily or weekly trigger with a time.',
    },
    'win-volume-extend-unallocated': {
        'diagnose': 'You have looked at both the volume and the disk layout.',
        'extend': 'The D: partition takes up the available space on disk 1.',
        'free': 'D: is at least 50% free.',
    },
    'win-winrm-remoting-failed': {
        'diagnose': 'You have tested WinRM or queried its service.',
        'listener_fw': 'A WinRM listener exists and its inbound firewall rule is enabled.',
        'remote': 'You have run `Test-WSMan FS01` from ADMIN-WS01.',
        'service': 'The WinRM service is running with an automatic start type.',
    },
    'win-wsus-client-not-reporting': {
        'diagnose': "You have read the WSUS address from the GPO, the server or the client's policy key.",
        'gpo': 'The GPO sets both WUServer and WUStatusServer to wsus01.',
        'refresh': 'WS-ENG-04 has applied the policy that points at wsus01.',
        'report': 'WSUS has received a report from WS-ENG-04.',
        'verify': 'You have queried WSUS after the report arrived.',
    },
}
