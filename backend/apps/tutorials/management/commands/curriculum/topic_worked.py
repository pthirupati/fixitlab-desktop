"""Walkthrough commands for topics whose own tool differs from their coarse bucket.

Without an entry here a course borrowed another tool's commands (a Pulumi course
taught ``terraform``, a Helm course ``kubectl`` only) or fell back to a
placeholder health check. Each step is (narration, command, sample output).
"""

INSPECT = "Inspect first: capture the current state as your baseline."
DETAIL = "Read the detail that explains why it is in that state."
CHANGE = "Make one small, reversible change."
VERIFY = "Verify with a check that would fail if the change had not worked."


def _steps(*pairs):
    narrations = (INSPECT, DETAIL, CHANGE, VERIFY)
    return [(narrations[i], cmd, out) for i, (cmd, out) in enumerate(pairs)]


TOPIC_WORKED: dict[str, list[tuple[str, str, str]]] = {
    "Pulumi": _steps(
        ("pulumi stack ls", "NAME  LAST UPDATE  RESOURCE COUNT\ndev*  2 hours ago  6"),
        ("pulumi preview --diff", "~ aws:s3/bucket:Bucket: (update)\n    ~ tags: { env: \"dev\" => \"staging\" }\nResources: ~ 1 to update, 5 unchanged"),
        ("pulumi up --yes", "Resources: ~ 1 updated, 5 unchanged\nDuration: 8s"),
        ("pulumi stack output", "OUTPUT      VALUE\nbucketName  assets-7f3a1c2"),
    ),
    "CloudFormation": _steps(
        ("aws cloudformation validate-template --template-body file://stack.yaml", "{\n    \"Parameters\": [],\n    \"Description\": \"web stack\"\n}"),
        ("aws cloudformation describe-stack-events --stack-name web --max-items 3", "UPDATE_ROLLBACK_COMPLETE  AWS::CloudFormation::Stack  web\nUPDATE_FAILED             AWS::EC2::Instance          App"),
        ("aws cloudformation deploy --template-file stack.yaml --stack-name web", "Successfully created/updated stack - web"),
        ("aws cloudformation detect-stack-drift --stack-name web", "{\n    \"StackDriftDetectionId\": \"b1c2d3e4\"\n}"),
    ),
    "Packer": _steps(
        ("packer init .", "Installed plugin github.com/hashicorp/amazon v1.3.2"),
        ("packer validate image.pkr.hcl", "The configuration is valid."),
        ("packer build image.pkr.hcl", "==> amazon-ebs.base: Creating AMI from instance\n--> amazon-ebs.base: AMIs were created: ami-0abc1234"),
        ("packer inspect image.pkr.hcl", "> builds:\n  > <unnamed build 0>: amazon-ebs.base"),
    ),
    "ArgoCD": _steps(
        ("argocd app list", "NAME  STATUS     HEALTH    SYNCPOLICY\nshop  OutOfSync  Degraded  <none>"),
        ("argocd app diff shop", "===== apps/Deployment shop/web ======\n<   image: shop/web:1.4\n>   image: shop/web:1.5"),
        ("argocd app sync shop", "Sync Status:   Synced\nPhase:         Succeeded"),
        ("argocd app wait shop --health", "Health Status: Healthy"),
    ),
    "Helm": _steps(
        ("helm list -n shop", "NAME  NAMESPACE  REVISION  STATUS  CHART\nweb   shop       3         failed  web-1.2.0"),
        ("helm history web -n shop", "REVISION  STATUS    DESCRIPTION\n2         deployed  Upgrade complete\n3         failed    Upgrade \"web\" failed"),
        ("helm rollback web 2 -n shop", "Rollback was a success! Happy Helming!"),
        ("helm status web -n shop", "STATUS: deployed\nREVISION: 4"),
    ),
    "OpenShift": _steps(
        ("oc get pods -n shop", "NAME        READY  STATUS            RESTARTS\nweb-1-abcde 0/1    CrashLoopBackOff  4"),
        ("oc logs web-1-abcde -n shop --previous", "mkdir: cannot create directory '/var/cache/web': Permission denied"),
        ("oc adm policy who-can use scc restricted-v2", "Groups: system:authenticated"),
        ("oc rollout status deployment/web -n shop", "deployment \"web\" successfully rolled out"),
    ),
    "Podman": _steps(
        ("podman ps -a", "CONTAINER ID  IMAGE                    STATUS      NAMES\n9f2c8e1a3b4d  localhost/web:latest     Exited (1)  web"),
        ("podman logs web", "Error: listen tcp :80: bind: permission denied"),
        ("podman run -d --replace --name web -p 8080:80 docker.io/library/nginx:alpine", "4c1d9a7e2f10"),
        ("podman generate kube web", "apiVersion: v1\nkind: Pod"),
    ),
    "Containerd": _steps(
        ("crictl ps -a", "CONTAINER  IMAGE         STATE   NAME\n1a2b3c4d   web:1.4       Exited  web"),
        ("crictl logs 1a2b3c4d", "Error: config file /etc/web.yaml not found"),
        ("ctr -n k8s.io images pull docker.io/library/nginx:alpine", "elapsed: 3.2 s  total: 17.6 Mi"),
        ("systemctl is-active containerd", "active"),
    ),
    "Cisco": _steps(
        ("show ip interface brief", "Interface           IP-Address   Status                Protocol\nGigabitEthernet0/1  10.0.0.1     administratively down down"),
        ("show running-config interface GigabitEthernet0/1", "interface GigabitEthernet0/1\n ip address 10.0.0.1 255.255.255.0\n shutdown"),
        ("configure terminal\ninterface GigabitEthernet0/1\nno shutdown\nend", "%LINK-3-UPDOWN: Interface GigabitEthernet0/1, changed state to up"),
        ("ping 10.0.0.2", "!!!!!\nSuccess rate is 100 percent (5/5)"),
    ),
    "VyOS": _steps(
        ("show interfaces", "Interface  IP Address   S/L  Description\neth0       10.0.0.1/24  u/u  uplink\neth1       -            u/D"),
        ("show ip route", "S>* 0.0.0.0/0 [1/0] via 10.0.0.254, eth0"),
        ("configure\nset interfaces ethernet eth1 address 192.168.10.1/24\ncommit-confirm 5", "commit confirmed will reboot in 5 minutes unless confirmed"),
        ("confirm\nsave", "Saving configuration to '/config/config.boot'...\nDone"),
    ),
    "MikroTik": _steps(
        ("/ip address print", "#  ADDRESS      NETWORK   INTERFACE\n0  10.0.0.1/24  10.0.0.0  ether1"),
        ("/ip route print where dst-address=0.0.0.0/0", "(no entries)"),
        ("/ip route add dst-address=0.0.0.0/0 gateway=10.0.0.254", ""),
        ("/ping 8.8.8.8 count=3", "sent=3 received=3 packet-loss=0%"),
    ),
    "pfSense": _steps(
        ("pfctl -si", "Status: Enabled for 4 days"),
        ("pfctl -sr", "block drop in log all\npass in quick on igb1 proto tcp to port 443"),
        ("pfctl -nf /tmp/rules.debug", ""),
        ("pfctl -ss", "igb1 tcp 10.0.1.20:51544 -> 10.0.2.10:443  ESTABLISHED:ESTABLISHED"),
    ),
    "MySQL": _steps(
        ("mysql -e \"SHOW FULL PROCESSLIST\"", "Id  User  db    Command  Time  State         Info\n42  app   shop  Query    38    Sending data  SELECT * FROM orders WHERE email = ..."),
        ("mysql shop -e \"EXPLAIN SELECT * FROM orders WHERE email='a@x.io'\"", "type  key   rows\nALL   NULL  1204331"),
        ("mysql shop -e \"CREATE INDEX idx_orders_email ON orders(email)\"", ""),
        ("mysql shop -e \"EXPLAIN SELECT * FROM orders WHERE email='a@x.io'\"", "type  key               rows\nref   idx_orders_email  3"),
    ),
    "SQLite": _steps(
        ("sqlite3 app.db \".tables\"", "orders  users"),
        ("sqlite3 app.db \"EXPLAIN QUERY PLAN SELECT * FROM orders WHERE user_id=7\"", "QUERY PLAN\n`--SCAN orders"),
        ("sqlite3 app.db \"CREATE INDEX idx_orders_user ON orders(user_id)\"", ""),
        ("sqlite3 app.db \"PRAGMA integrity_check\"", "ok"),
    ),
    "MongoDB": _steps(
        ("mongosh shop --eval \"db.orders.countDocuments()\"", "1204331"),
        ("mongosh shop --eval \"db.orders.find({email:'a@x.io'}).explain('executionStats').executionStats\"", "totalDocsExamined: 1204331, nReturned: 3"),
        ("mongosh shop --eval \"db.orders.createIndex({email:1})\"", "email_1"),
        ("mongosh --eval \"rs.status().members.map(m => m.stateStr)\"", "[ 'PRIMARY', 'SECONDARY', 'SECONDARY' ]"),
    ),
    "Redis": _steps(
        ("redis-cli ping", "PONG"),
        ("redis-cli info memory", "used_memory_human:1.96G\nmaxmemory_human:2.00G\nmaxmemory_policy:noeviction"),
        ("redis-cli config set maxmemory-policy allkeys-lru", "OK"),
        ("redis-cli info stats", "evicted_keys:1532\nrejected_connections:0"),
    ),
    "Azure": _steps(
        ("az account show --query name -o tsv", "lab-subscription"),
        ("az vm list -d -g shop-rg -o table", "Name    PowerState      PublicIps\nweb-01  VM deallocated"),
        ("az vm start -g shop-rg -n web-01", ""),
        ("az vm get-instance-view -g shop-rg -n web-01 --query instanceView.statuses[1].displayStatus -o tsv", "VM running"),
    ),
    "GCP": _steps(
        ("gcloud config get-value project", "shop-lab"),
        ("gcloud compute instances list", "NAME    ZONE           STATUS\nweb-01  us-central1-a  TERMINATED"),
        ("gcloud compute instances start web-01 --zone us-central1-a", "Updated [.../instances/web-01]."),
        ("gcloud compute firewall-rules list", "NAME        DIRECTION  ALLOW\nallow-http  INGRESS    tcp:80"),
    ),
    "Jenkins": _steps(
        ("curl -s -u $USER:$TOKEN http://localhost:8080/job/shop/lastBuild/api/json", "{\"number\":41,\"result\":\"FAILURE\"}"),
        ("curl -s -u $USER:$TOKEN http://localhost:8080/job/shop/41/consoleText | tail -3", "ERROR: No credentials with id 'registry-creds'\nFinished: FAILURE"),
        ("curl -s -X POST -u $USER:$TOKEN http://localhost:8080/job/shop/build", ""),
        ("curl -s -u $USER:$TOKEN http://localhost:8080/job/shop/lastBuild/api/json", "{\"number\":42,\"result\":\"SUCCESS\"}"),
    ),
    "DevOps": _steps(
        ("git log --oneline -3", "a1b2c3d Bump image to 1.5\n9f8e7d6 Add health check"),
        ("docker inspect --format '{{.Config.Image}}' web", "shop/web:1.4"),
        ("docker compose up -d --wait", "Container shop-web-1  Healthy"),
        ("curl -s http://localhost:8080/health", "{\"status\":\"ok\",\"version\":\"1.5\"}"),
    ),
    "DevSecOps": _steps(
        ("gitleaks detect --source . --no-banner", "Finding: AWS_SECRET_ACCESS_KEY=REDACTED\nleaks found: 1"),
        ("trivy image --severity HIGH,CRITICAL shop/web:1.4", "Total: 2 (HIGH: 1, CRITICAL: 1)"),
        ("docker build -t shop/web:1.5 .", "Successfully tagged shop/web:1.5"),
        ("trivy image --severity HIGH,CRITICAL shop/web:1.5", "Total: 0 (HIGH: 0, CRITICAL: 0)"),
    ),
    "Cybersecurity": _steps(
        ("ss -tlnp", "LISTEN 0.0.0.0:22\nLISTEN 0.0.0.0:3306"),
        ("journalctl -u sshd --since today | grep -c 'Failed password'", "412"),
        ("sudo ufw deny 3306/tcp", "Rule added"),
        ("sudo ufw status numbered", "[ 1] 3306/tcp  DENY IN  Anywhere"),
    ),
    "Security": _steps(
        ("sshd -T | grep -E '^(permitrootlogin|passwordauthentication)'", "permitrootlogin yes\npasswordauthentication yes"),
        ("find / -xdev -perm -4000 -type f", "/usr/bin/passwd\n/usr/bin/sudo"),
        ("printf 'PermitRootLogin no\\nPasswordAuthentication no\\n' | sudo tee /etc/ssh/sshd_config.d/00-hardening.conf", "PermitRootLogin no\nPasswordAuthentication no"),
        ("sudo sshd -t && sudo systemctl reload sshd", ""),
    ),
    "SIEM": _steps(
        ("curl -s localhost:9200/_cluster/health?pretty", "\"status\" : \"yellow\""),
        ("curl -s 'localhost:9200/auth-*/_count?q=event.outcome:failure'", "{\"count\":412}"),
        ("curl -s 'localhost:9200/auth-*/_search?q=event.outcome:failure&size=1&sort=@timestamp:desc&filter_path=hits.hits._source.source.ip'", "{\"hits\":{\"hits\":[{\"_source\":{\"source\":{\"ip\":\"203.0.113.9\"}}}]}}"),
        ("curl -s 'localhost:9200/_cat/indices/auth-*?v'", "health index          docs.count\ngreen  auth-2026.05.04 18211"),
    ),
    "SOC": _steps(
        ("grep 'Failed password' /var/log/secure | awk '{print $(NF-3)}' | sort | uniq -c | sort -rn | head -3", "  398 203.0.113.9\n   11 198.51.100.4"),
        ("grep 'Accepted' /var/log/secure | grep 203.0.113.9", "Accepted password for deploy from 203.0.113.9 port 50122 ssh2"),
        ("sudo firewall-cmd --add-rich-rule='rule family=ipv4 source address=203.0.113.9 drop'", "success"),
        ("sudo firewall-cmd --list-rich-rules", "rule family=\"ipv4\" source address=\"203.0.113.9\" drop"),
    ),
    "Nginx": _steps(
        ("nginx -t", "nginx: [emerg] host not found in upstream \"app:8000\""),
        ("tail -n 2 /var/log/nginx/error.log", "connect() failed (111: Connection refused) while connecting to upstream"),
        ("sudo nginx -s reload", ""),
        ("curl -sI http://localhost/", "HTTP/1.1 200 OK\nServer: nginx"),
    ),
    "Java": _steps(
        ("java -version 2>&1 | head -1", "openjdk version \"17.0.10\""),
        ("mvn -q dependency:tree -Dincludes=com.google.guava", "com.google.guava:guava:jar:31.1-jre:compile"),
        ("mvn -q package", ""),
        ("jcmd $(pgrep -f app.jar) GC.heap_info", "garbage-first heap   total 262144K, used 91234K"),
    ),
    "JavaScript": _steps(
        ("node --version", "v20.11.1"),
        ("node -e \"console.log(0.1 + 0.2 === 0.3, [10, 1, 2].sort())\"", "false [ 1, 10, 2 ]"),
        ("node -e \"console.log([10, 1, 2].sort((a, b) => a - b))\"", "[ 1, 2, 10 ]"),
        ("node --test", "# pass 4\n# fail 0"),
    ),
    "TypeScript": _steps(
        ("npx tsc --version", "Version 5.4.5"),
        ("npx tsc --noEmit", "src/user.ts(12,5): error TS2322: Type 'string | undefined' is not assignable to type 'string'."),
        ("npx tsc --noEmit --strict", "Found 0 errors."),
        ("node --test dist/", "# pass 4\n# fail 0"),
    ),
    "Node.js": _steps(
        ("node --version", "v20.11.1"),
        ("npm ls --depth=0", "shop@1.0.0\n└── express@4.19.2"),
        ("npm ci", "added 64 packages in 2s"),
        ("curl -s http://localhost:3000/health", "{\"status\":\"ok\"}"),
    ),
    "Express.js": _steps(
        ("npm ls express", "shop@1.0.0\n└── express@4.19.2"),
        ("curl -i http://localhost:3000/api/users/999", "HTTP/1.1 500 Internal Server Error"),
        ("DEBUG=express:router node server.js", "express:router dispatching GET /api/users/999"),
        ("curl -i http://localhost:3000/api/users/999", "HTTP/1.1 404 Not Found"),
    ),
    "Backend": _steps(
        ("curl -i http://localhost:8000/api/orders/999", "HTTP/1.1 500 Internal Server Error"),
        ("tail -n 3 app.log", "KeyError: 'order'"),
        ("curl -i -X POST http://localhost:8000/api/orders -H 'Idempotency-Key: k1' -d '{\"sku\":\"A1\"}'", "HTTP/1.1 201 Created"),
        ("curl -i http://localhost:8000/api/orders/999", "HTTP/1.1 404 Not Found"),
    ),
    "Frontend": _steps(
        ("npm run build", "dist/assets/index.js  512.40 kB"),
        ("npx lighthouse http://localhost:5173 --only-categories=accessibility --quiet", "Accessibility: 71"),
        ("npm test", "Tests  12 passed (12)"),
        ("npm run build", "dist/assets/index.js  188.10 kB"),
    ),
    "HTML": _steps(
        ("npx html-validate index.html", "error  <img> is missing required \"alt\" attribute  wcag/h37\nerror  Heading level can only increase by one level  heading-level"),
        ("grep -n '<img' index.html", "14:  <img src=\"logo.png\">"),
        ("sed -i 's|<img src=\"logo.png\">|<img src=\"logo.png\" alt=\"Shop logo\">|' index.html", ""),
        ("npx html-validate index.html", "error  Heading level can only increase by one level  heading-level"),
    ),
    "CSS": _steps(
        ("npx stylelint styles.css", "12:3  Unexpected duplicate property \"width\""),
        ("grep -n 'width' styles.css", "11:  width: 100%;\n12:  width: 960px;"),
        ("sed -i '12s/width: 960px/max-width: 960px/' styles.css", ""),
        ("npx stylelint styles.css && echo clean", "clean"),
    ),
    "React": _steps(
        ("npm ls react", "shop@1.0.0\n└── react@18.3.1"),
        ("npx eslint src/", "src/Cart.jsx 14:6  warning  React Hook useEffect has a missing dependency: 'userId'"),
        ("npm test", "Tests  12 passed (12)"),
        ("npm run build", "built in 3.21s"),
    ),
    "Next.js": _steps(
        ("npx next --version", "Next.js v14.2.3"),
        ("npm run build", "Route (app)      Size\n○ /              1.2 kB\nλ /products/[id] 2.4 kB"),
        ("npm run start", "Ready on http://localhost:3000"),
        ("curl -sI http://localhost:3000/ | grep -i x-nextjs-cache", "x-nextjs-cache: HIT"),
    ),
    "Prompt Engineering": _steps(
        ("cat prompts/v1.txt", "Summarize this ticket."),
        ("cat evals/cases.jsonl | head -1", "{\"input\":\"disk full on db-01\",\"must_include\":[\"db-01\",\"disk\"]}"),
        ("cp prompts/v1.txt prompts/v2.txt && echo 'Reply as: host, symptom, next step.' >> prompts/v2.txt", ""),
        ("diff prompts/v1.txt prompts/v2.txt", "1a2\n> Reply as: host, symptom, next step."),
    ),
    "AI Engineering": _steps(
        ("python -m pip show torch | head -2", "Name: torch\nVersion: 2.3.0"),
        ("python evaluate.py --split test", "accuracy=0.71  n=500"),
        ("python train.py --seed 42 --lr 3e-4", "epoch 3/3 val_loss=0.412"),
        ("python evaluate.py --split test", "accuracy=0.78  n=500"),
    ),
    "AI Infrastructure": _steps(
        ("nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv", "index, utilization.gpu [%], memory.used [MiB]\n0, 3 %, 39012 MiB"),
        ("kubectl get pods -n training", "NAME        READY  STATUS\ntrain-0     0/1    Pending"),
        ("kubectl describe pod train-0 -n training | tail -2", "0/3 nodes are available: 3 Insufficient nvidia.com/gpu."),
        ("kubectl get nodes -o custom-columns=NODE:.metadata.name,GPU:.status.allocatable.nvidia\\\\.com/gpu", "NODE     GPU\nnode-01  8"),
    ),
    "Data Science": _steps(
        ("python -c \"import pandas as pd; df=pd.read_csv('sales.csv'); print(df.shape)\"", "(10432, 6)"),
        ("python -c \"import pandas as pd; print(pd.read_csv('sales.csv').isna().sum().head(2))\"", "date      0\nrevenue  41"),
        ("python -c \"import pandas as pd; df=pd.read_csv('sales.csv').dropna(subset=['revenue']); df.to_csv('clean.csv', index=False)\"", ""),
        ("python -c \"import pandas as pd; print(pd.read_csv('clean.csv').revenue.isna().sum())\"", "0"),
    ),
    "Bare Metal": _steps(
        ("ipmitool -I lanplus -H 10.0.9.11 -U admin -a chassis status", "System Power         : off"),
        ("ipmitool -I lanplus -H 10.0.9.11 -U admin -a sel list | tail -2", "Power Supply #0x52 | Power Supply AC lost"),
        ("ipmitool -I lanplus -H 10.0.9.11 -U admin -a chassis bootdev pxe", "Set Boot Device to pxe"),
        ("ipmitool -I lanplus -H 10.0.9.11 -U admin -a chassis power on", "Chassis Power Control: Up/On"),
    ),
    "MAAS": _steps(
        ("maas admin machines read | jq -r '.[] | \"\\(.hostname) \\(.status_name)\"'", "node01 Ready\nnode02 Failed commissioning"),
        ("maas admin node-results read system_id=abc123 | jq -r '.results[] | .name' | head -2", "00-maas-01-lshw\n20-maas-02-dhcp-unconfigured-ifaces"),
        ("maas admin machine commission abc123", "\"status_name\": \"Commissioning\""),
        ("maas admin machine read abc123 | jq -r .status_name", "Ready"),
    ),
    "GPU": _steps(
        ("nvidia-smi -L", "GPU 0: NVIDIA A100-SXM4-40GB"),
        ("dmesg | grep -i xid | tail -1", "NVRM: Xid (PCI:0000:07:00): 79, GPU has fallen off the bus."),
        ("sudo nvidia-smi -pm 1", "Enabled persistence mode for GPU 00000000:07:00.0."),
        ("dcgmi diag -r 1", "Deployment  Pass"),
    ),
    "ELK": _steps(
        ("curl -s localhost:9200/_cluster/health?pretty", "\"status\" : \"red\",\n\"unassigned_shards\" : 5"),
        ("curl -s 'localhost:9200/_cluster/allocation/explain?filter_path=allocate_explanation'", "{\"allocate_explanation\":\"disk watermark exceeded\"}"),
        ("curl -s -X DELETE localhost:9200/logs-2026.01.01", "{\"acknowledged\":true}"),
        ("curl -s localhost:9200/_cat/health?h=status", "green"),
    ),
    "Loki": _steps(
        ("curl -s http://localhost:3100/ready", "ready"),
        ("logcli query '{job=\"api\"} |= \"error\"' --limit=2", "level=error msg=\"db timeout\""),
        ("logcli instant-query 'sum(rate({job=\"api\"} |= \"error\" [5m]))'", "value: 0.42"),
        ("logcli labels job", "api\nweb"),
    ),
    "Jaeger": _steps(
        ("curl -s http://localhost:16686/api/services", "{\"data\":[\"web\",\"api\"]}"),
        ("curl -s 'http://localhost:16686/api/traces?service=api&minDuration=1s&limit=1' | jq '.data[0].spans | length'", "14"),
        ("export OTEL_TRACES_SAMPLER=parentbased_traceidratio OTEL_TRACES_SAMPLER_ARG=0.1", ""),
        ("curl -s http://localhost:14269/metrics | grep jaeger_collector_spans_received_total | head -1", "jaeger_collector_spans_received_total 18211"),
    ),
    "Tempo": _steps(
        ("curl -s http://localhost:3200/ready", "ready"),
        ("curl -s -G http://localhost:3200/api/search --data-urlencode 'q={ duration > 1s }' --data-urlencode limit=1", "{\"traces\":[{\"traceID\":\"2f3e0a\",\"durationMs\":1830}]}"),
        ("curl -s http://localhost:3200/api/traces/2f3e0a | jq '.batches | length'", "3"),
        ("curl -s http://localhost:3200/metrics | grep tempo_distributor_spans_received_total | head -1", "tempo_distributor_spans_received_total{tenant=\"single-tenant\"} 9120"),
    ),
    "Nmap": _steps(
        ("nmap -sn 10.0.1.0/24", "Nmap done: 256 IP addresses (4 hosts up)"),
        ("nmap -sS -p- 10.0.1.20", "22/tcp   open  ssh\n8080/tcp open  http-proxy"),
        ("nmap -sV -p 8080 10.0.1.20", "8080/tcp open  http  Jetty 9.4"),
        ("nmap -p 8080 10.0.1.20", "8080/tcp filtered http-proxy"),
    ),
    "Wireshark": _steps(
        ("tshark -D", "1. eth0\n2. lo (Loopback)"),
        ("tshark -i eth0 -f 'tcp port 443' -c 100 -w /tmp/tls.pcapng", "100 packets captured"),
        ("tshark -r /tmp/tls.pcapng -Y 'tcp.analysis.retransmission' | wc -l", "7"),
        ("tshark -r /tmp/tls.pcapng -q -z conv,tcp", "TCP Conversations\n10.0.1.5:51544 <-> 10.0.1.20:443"),
    ),
    "PeopleSoft": _steps(
        ("psadmin -c sstatus -d HRDMO", "PSAPPSRV  IDLE\nPSQRYSRV  STOPPED"),
        ("tail -n 2 $PS_CFG_HOME/appserv/HRDMO/LOGS/APPSRV.LOG", "PSQRYSRV: failed to connect to database"),
        ("psadmin -c boot -d HRDMO", "exec PSQRYSRV ... process id=4211 ... Started."),
        ("psadmin -c sstatus -d HRDMO", "PSAPPSRV  IDLE\nPSQRYSRV  IDLE"),
    ),
    "Simulation": _steps(
        ("hostname; id", "lab-01\nuid=1000(learner) gid=1000(learner)"),
        ("systemctl --failed", "nginx.service loaded failed failed"),
        ("sudo systemctl restart nginx", ""),
        ("systemctl is-active nginx", "active"),
    ),
}

# Topics whose coarse bucket would pull in another product's analogy, concepts,
# cheat sheet or pitfalls.
NOT_IN_BUCKET = {"pulumi", "cloudformation", "packer", "cisco", "mikrotik", "pfsense", "mongodb", "redis", "argocd"}
