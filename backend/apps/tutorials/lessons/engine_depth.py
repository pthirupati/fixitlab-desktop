"""Docker and Kubernetes incident lessons on the graded labs' engines: diagnose, repair, verify.

Each lesson has its own scenario (lesson_worlds_rescenario.py), so that reading it does not give away a graded lab.
The repair task passes only when the state checks of that scenario pass."""
from __future__ import annotations

from ..lesson_worlds_rescenario import CHECKS
from .track_kit import lesson, see, task


def _incident(console, key, slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures,
              real_world, look, look_how, fix_title, fix_say, fix, hints, verify, verify_how, quiz, look_codes=(0,),
              minutes=20):
    def repaired(env):
        return CHECKS[key](env.consoles[console].data())

    return lesson(
        slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
        (see("look", "Collect the evidence", "Read the state before changing anything.", look, how=look_how, ok_codes=look_codes),
         task("repair", fix_title, fix_say, repaired, fix, hints),
         see("verify", "Prove the repair", "Check the result from the outside.", verify, how=verify_how)),
        quiz, consoles=((console, key),), minutes=minutes)


def _docker(key, *args, **kwargs):
    return _incident("dockerhost-world", key, args[0], "Docker", *args[1:], **kwargs)


def _kube(key, *args, **kwargs):
    return _incident("kube-world", key, args[0], "Kubernetes", *args[1:], **kwargs)


# =========================================================================== Docker
DOCKER_PORT = _docker(
    "resc-docker-port",
    "docker-publish-ports", "beginner", "Publish a port that is free and points at the application",
    "Find what holds a host port, then map a free one to the port the application really listens on.",
    "A container has its own network. -p HOST:CONTAINER opens one door on the host and leads it to one door in the container.",
    "A building's street number and the flat number inside it.",
    "Two services cannot share a host port, and a mapping to the wrong inside port looks like a broken application.",
    ["published port | a host port forwarded into a container", "container port | the port the application listens on",
     "EXPOSE | the image's note of which port it uses", "port conflict | two listeners asking for the same host port"],
    "flowchart LR\n  user[\"client\"] -->|9090| ui[\"billing-ui\"]\n  user -->|9091| app[\"catalog container port 4000\"]",
    ["host port | the address clients use | the run command is refused", "container port | where the app listens | empty reply",
     "docker ps | shows the mapping | you guess instead of reading"],
    ["port is already allocated | ss -ltn and docker ps | choose a free host port",
     "Empty reply from server | docker inspect the image | map to the exposed port",
     "Works on the host only | look for 127.0.0.1 in docker ps | publish on 0.0.0.0 if others need it"],
    "Never stop someone else's service to free a port; pick another one and record it.",
    ["ss -ltn", "docker ps"], "9090 is already listening and docker ps shows that billing-ui publishes it.",
    "Run catalog on a free port", "Remove the failed container and run catalog on host port 9091, mapped to port 4000.",
    ["docker rm catalog", "docker run -d --name catalog -p 9091:4000 northwind/catalog:5.1"],
    ["The application listens on 4000, not 80.", "docker inspect northwind/catalog:5.1 lists ExposedPorts."],
    ["curl localhost:9091", "curl localhost:9090"], "Both answer: the new service and the untouched billing UI.",
    ("In -p 9091:4000, what is 4000?", ["The host port", "The port inside the container", "The container id", "A memory limit"], 1,
     "The order is host first, container second."))


DOCKER_NETWORKS = _docker(
    "resc-docker-network",
    "docker-network-isolation", "intermediate", "Name resolution and isolation with user-defined networks",
    "Give containers names they can resolve, and keep the web tier away from the database.",
    "Containers on a network you create can find each other by name. Containers on different networks cannot reach each other.",
    "Separate meeting rooms: people in one room can call each other by name, people in another cannot hear them.",
    "A flat network lets a compromised web server talk straight to the database.",
    ["bridge network | a private virtual switch on one host", "embedded DNS | name lookup on user-defined networks",
     "default bridge | the built-in network without name lookup", "network segmentation | only allowing the paths you need"],
    "flowchart LR\n  gateway --- edge((\"edge\")) --- billing\n  billing --- data((\"data\")) --- ledger[\"ledger-db\"]",
    ["edge network | gateway to billing | gateway cannot call billing by name", "data network | billing to database | billing cannot resolve ledger-db",
     "disconnecting bridge | removes the side path | gateway can still reach the database by address"],
    ["could not translate host name | docker logs and docker network inspect | put both containers on one user-defined network",
     "Web can reach the database | docker network inspect bridge | disconnect both from the default bridge",
     "The application stays stopped | docker ps -a | start it after the networks exist"],
    "Draw the allowed paths first, then create one network per path.",
    ["docker logs billing", "docker ps -a"], "billing cannot translate the host name ledger-db and has exited.",
    "Separate the tiers", "Create edge and data networks, connect each container to what it needs, and start billing.",
    ["docker network create edge", "docker network create data", "docker network connect edge gateway",
     "docker network connect edge billing", "docker network connect data billing", "docker network connect data ledger-db",
     "docker network disconnect bridge gateway", "docker network disconnect bridge ledger-db", "docker start billing"],
    ["billing is the only container on both networks.", "Leaving gateway and ledger-db on the default bridge keeps a path between them."],
    ["docker exec gateway curl -s http://billing:7000/health", "docker network inspect data"],
    "gateway reaches billing by name, and the data network lists only billing and ledger-db.",
    ("Why does the middle tier need to be on two networks?",
     ["For speed", "It is the only allowed path between web and the database", "Docker requires two", "To save addresses"], 1,
     "The middle tier joins the two segments."), minutes=25)


DOCKER_VOLUME_OWNER = _docker(
    "resc-docker-volume",
    "docker-volume-ownership", "intermediate", "A non-root container cannot write its volume",
    "Repair volume ownership from a throw-away container without losing data or running the service as root.",
    "A volume keeps files with numeric owners. The application's user must own what it writes.",
    "A locker assigned to one badge number: your badge must match.",
    "The quick fix, running as root, removes a protection you wanted.",
    ["named volume | storage managed by Docker", "uid | the numeric identity of a user",
     "helper container | a temporary container used for one repair", "PermissionError | the kernel refused the access"],
    "flowchart LR\n  helper[\"alpine helper (root)\"] -->|chown 10002| vol[(\"ledger-store\")]\n  app[\"ledger uid 10002\"] --> vol",
    ["volume | holds the data | entries lost if deleted", "ownership | lets uid 10002 write | the app exits at start",
     "USER in the image | keeps the app unprivileged | a compromise gets root"],
    ["PermissionError at start | docker logs | chown the volume to the app's uid",
     "Data missing after the fix | docker volume ls | mount the same volume name",
     "Fix lost on recreate | where the chown ran | change the volume, not the container layer"],
    "Record the uid an image runs as; storage teams need it for every new volume.",
    ["docker logs ledger", "docker volume ls"], "The log shows a PermissionError under /data/ledger.",
    "Fix the owner and start", "Give the volume to uid and gid 10002 from a helper container, then start ledger.",
    ["docker run --rm -v ledger-store:/data/ledger alpine chown -R 10002:10002 /data/ledger", "docker start ledger"],
    ["Use --rm so the helper leaves nothing behind.", "Do not add -u root to the service."],
    ["docker ps", "docker run --rm -v ledger-store:/data/ledger alpine cat /data/ledger/ledger.db"],
    "ledger is Up and the file still has its original entries.",
    ("Why not run the service as root?",
     ["It is slower", "It gives a compromised service far more power", "Volumes forbid it", "It deletes data"], 1,
     "Fix the ownership, keep the low privilege."))


DOCKER_OOM = _docker(
    "resc-docker-oom",
    "docker-memory-limits", "intermediate", "A container killed for using too much memory",
    "Confirm an out-of-memory kill and raise the limit within the host's budget.",
    "A memory limit is a ceiling. A process that goes over it is killed by the kernel.",
    "A lift with a weight limit that stops the moment it is exceeded.",
    "Restart loops waste the whole day when nobody reads why the process died.",
    ["memory limit | the most a container may use", "OOM killer | the kernel ending a process to free memory",
     "exit code 137 | ended by signal 9", "restart policy | what Docker does after an exit"],
    "flowchart LR\n  app[\"etl\"] -->|over 192m| killer[\"kernel OOM killer\"] --> exit[\"exit 137\"] --> policy[\"restart\"] --> app",
    ["limit | protects neighbours | one service starves the host", "swap limit | total with swap | an update is refused",
     "host budget | sum of all limits | the host runs out of memory"],
    ["Restarting again and again | docker inspect State.OOMKilled | raise the limit or reduce memory use",
     "Update refused | compare memory and memory-swap | set both together",
     "Neighbours slow | docker stats | keep the sum of limits within the host"],
    "Size limits from the measured working set, not from a round number.",
    ["docker inspect -f '{{.State.OOMKilled}}' etl", "docker ps"], "The first command prints true.",
    "Raise the limit and let it settle", "Give etl 640 MB (1280 MB with swap) and wait for the restart policy to bring it up.",
    ["docker update -m 640m --memory-swap 1280m etl", "sleep 20"],
    ["docker update changes limits on an existing container.", "Do not shrink the neighbours: they use 1280 MB of the 2 GB."],
    ["docker ps", "docker stats --no-stream"], "etl stays Up and its usage is below the new limit.",
    ("What does exit code 137 mean?", ["Normal exit", "Killed with signal 9, often out of memory", "Image missing", "Port in use"], 1,
     "128 plus signal 9."))


DOCKER_CONTAINERD = _docker(
    "resc-docker-containerd",
    "docker-runtime-architecture", "advanced", "The engine answers but containers will not start",
    "Trace a failure through dockerd to containerd, repair it and make the repair survive a reboot.",
    "The docker command talks to dockerd, and dockerd asks containerd to create the container.",
    "A front desk that still answers the phone while the workshop behind it is closed.",
    "docker ps working does not mean the runtime is healthy.",
    ["dockerd | the Docker daemon and API", "containerd | the service that runs containers",
     "socket | the file two services talk through", "enabled unit | a service that starts at boot"],
    "flowchart LR\n  cli[\"docker CLI\"] --> dockerd --> containerd --> ctr[\"container processes\"]",
    ["dockerd | API, networks, volumes | every docker command fails", "containerd | container lifecycle | start fails, list still works",
     "systemd enable | starts at boot | the fault returns after reboot"],
    ["failed to connect to containerd | systemctl status containerd | start the unit",
     "Works until the next reboot | systemctl is-enabled containerd | enable the unit",
     "Still failing | journalctl -u containerd | read the unit's own error"],
    "Monitor the runtime itself, not only the API answering.",
    ["docker start quotes", "systemctl status containerd"],
    "The start fails naming containerd, and the unit is not active. Read its Loaded line: it is masked.",
    "Repair the runtime", "Unmask containerd, enable and start it, then start quotes.",
    ["sudo systemctl unmask containerd", "sudo systemctl enable --now containerd", "docker start quotes"],
    ["A masked unit refuses every start until it is unmasked.", "enable --now does both steps.", "portal must be left alone."],
    ["systemctl is-enabled containerd", "curl http://localhost:8095/health"], "enabled, and the service answers.",
    ("Which component actually creates the container process?", ["The docker CLI", "containerd", "The registry", "compose"], 1,
     "dockerd delegates to containerd."), look_codes=(0, 1, 3))


DOCKER_LOGS = _docker(
    "resc-docker-logs",
    "docker-log-rotation", "advanced", "A container log fills the host disk",
    "Find the log that ate the disk and recreate the service with rotation.",
    "Docker keeps what a container prints. Without a limit that file grows until the disk is full.",
    "A bin that nobody ever empties.",
    "A full disk stops every container on the host, not only the noisy one.",
    ["logging driver | where container output goes", "max-size | size at which a log file is rotated",
     "max-file | how many rotated files are kept", "recreate | remove and run again with new options"],
    "flowchart LR\n  app[\"relay output\"] --> log[\"json log file\"] --> disk[\"host disk\"]\n  rot[\"max-size and max-file\"] --> log",
    ["rotation | bounds log space | the disk fills", "inspect | records current settings | the new container loses one",
     "named volume | keeps the cache | data lost on recreate"],
    ["Disk nearly full, images small | du on the containers directory | look at the json log files",
     "Options will not apply | log options are fixed at creation | recreate the container",
     "Service changed after recreate | compare docker inspect | repeat every option"],
    "Set default log limits in daemon.json so new containers are safe from the start.",
    ["df -h", "docker inspect relay"], "The disk is nearly full; note the environment, volume, port and restart policy of relay.",
    "Recreate with bounded logs", "Run relay again with the same settings plus a 20 MB, four-file log limit.",
    ["docker rm -f relay",
     "docker run -d --name relay --restart always -p 9443:9443 -e TARGET=collector.internal:9443 -v relay-spool:/var/spool/relay "
     "--log-opt max-size=20m --log-opt max-file=4 northwind/relay:4.2"],
    ["Removing the old container removes its log file.", "Keep the relay-spool volume."],
    ["df -h", "curl localhost:9443"], "The disk is well below 75% and relay answers.",
    ("Why must the container be recreated?",
     ["Docker restarts are slow", "Log options are fixed when a container is created", "The image is wrong", "Volumes require it"], 1,
     "An existing container keeps its log configuration."))


DOCKER_ROLLBACK = _docker(
    "resc-docker-rollback",
    "docker-rollback-release", "production", "Roll back a bad release with the same settings",
    "Read the crash, record the runtime configuration and recreate the service on the previous image.",
    "A rollback is the old image run with exactly the same options.",
    "Swapping back the old part without rewiring anything around it.",
    "A rollback that forgets one option creates a second incident.",
    ["image tag | a named version", "runtime configuration | env, ports, volumes, network, limits and policy",
     "crash loop | start, fail, restart", "rollback | return to the last good version"],
    "flowchart LR\n  bad[\"billing:7.4 exits\"] --> inspect[\"record options\"] --> old[\"run billing:7.3 with them\"] --> vol[(\"billing-data\")]",
    ["docker inspect | source of truth for options | settings guessed", "named volume | billing data | data loss if removed",
     "health request | proves service | a silent failure ships"],
    ["FATAL missing setting | docker logs | roll back, then fix the release",
     "Service up but unreachable | compare ports and network | recreate with the recorded values",
     "Empty data | docker volume ls | mount the original volume"],
    "Keep the run options in a compose file or pipeline so rollback is one change of tag.",
    ["docker logs billing", "docker inspect billing"], "The log names a missing setting; inspect lists every option to repeat.",
    "Recreate on 7.3", "Replace billing with northwind/billing:7.3 using the same network, port, env, volume, policy, memory and label.",
    ["docker rm -f billing",
     "docker run -d --name billing --network payments-net -p 8120:8120 -e DB_HOST=billing-db -e CURRENCY=EUR "
     "-v billing-data:/var/lib/billing --restart always --memory 384m -l team=billing northwind/billing:7.3"],
    ["Never remove the billing-data volume.", "Copy each option from docker inspect."],
    ["docker ps", "curl http://localhost:8120/health"], "billing is Up on 7.3 and the health request answers.",
    ("What must stay identical in a rollback?",
     ["Only the name", "The runtime options and data volume", "The image tag", "The container id"], 1,
     "Only the image version changes."), minutes=25)


DOCKER_RESTART = _docker(
    "resc-docker-restart",
    "docker-restart-policies", "production", "Containers that do not come back, and one that never stops",
    "Choose restart policies, repair a crash loop and prove recovery by restarting the daemon.",
    "The restart policy tells Docker what to do when a container exits or the daemon starts.",
    "Standing instructions for the night shift: what to switch back on after a power cut.",
    "A service that does not return after maintenance is found by customers first.",
    ["no | never restart", "on-failure | restart after a failing exit, optionally a limited number of times",
     "always | restart whatever the exit", "unless-stopped | like always, but respects a manual stop"],
    "flowchart TB\n  daemon[\"daemon restarts\"] --> a[\"unless-stopped: returns\"]\n  daemon --> b[\"no policy: stays stopped\"]",
    ["policy | recovery behaviour | silent outage", "retry limit | stops endless loops | logs and CPU burn",
     "daemon restart test | proof | surprise at the next patch"],
    ["Stopped after maintenance | docker inspect RestartPolicy | set unless-stopped",
     "Restarting forever | docker logs | fix the configuration and limit retries",
     "Env cannot be edited | it is fixed at creation | recreate the container"],
    "Test recovery deliberately during a change window.",
    ["docker ps -a", "docker logs sync"], "sync is restarting and its log says which SYNC_WINDOW values are accepted.",
    "Set policies and prove them",
    "Give mq a policy, recreate sync with a valid window and a retry limit, restart the daemon and start sync.",
    ["docker update --restart unless-stopped mq", "docker rm -f sync",
     "docker run -d --name sync --restart on-failure:3 -e SYNC_WINDOW=hourly northwind/sync:1.0",
     "sudo systemctl restart docker", "docker start sync"],
    ["docker update changes a policy without recreating.", "on-failure containers are not started by a daemon restart."],
    ["docker ps", "docker inspect -f '{{.RestartCount}}' sync"], "mq returned by itself and sync is not looping.",
    ("Which policy respects a manual docker stop across a daemon restart?", ["always", "unless-stopped", "no", "none of them"], 1,
     "always starts it again after the daemon restarts."))


# =========================================================================== Kubernetes
KUBE_CONFIG = _kube(
    "resc-kube-config",
    "kubernetes-configmaps-and-secrets", "beginner", "A pod that cannot start without its configuration",
    "Supply a missing Secret and correct a ConfigMap so the application starts.",
    "Settings live in ConfigMaps, passwords in Secrets, and the pod asks for them by name and key.",
    "A recipe that lists ingredients: if one is missing from the shelf, cooking cannot begin.",
    "A wrong key name stops every replica at once.",
    ["ConfigMap | non-secret settings", "Secret | sensitive values", "key reference | which entry a variable reads",
     "CrashLoopBackOff | repeated failure with growing delay"],
    "flowchart LR\n  cm[\"ConfigMap invoicer-settings\"] --> pod[\"invoicer pod env\"]\n  sec[\"Secret invoicer-smtp\"] --> pod --> relay[\"mailrelay service\"]",
    ["ConfigMap | settings | config error or wrong host", "Secret | credential | container cannot be created",
     "events | say what is missing | you debug the wrong thing"],
    ["CreateContainerConfigError | kubectl describe pod | create the missing key or object",
     "Starts then exits | kubectl logs | correct the value",
     "Change has no effect | env is read at start | restart or roll the pods"],
    "Keep configuration per environment in version control, and Secrets in a secret store.",
    ["kubectl get pods -n billing", "kubectl describe pod -n billing -l app=invoicer"], "The events name what cannot be found.",
    "Supply the configuration", "Create the invoicer-smtp Secret with a token key and point SMTP_HOST at the mailrelay Service.",
    ["kubectl create secret generic invoicer-smtp -n billing --from-literal=token=lesson-only-token",
     "kubectl patch configmap invoicer-settings -n billing --type=merge -p '{\"data\":{\"SMTP_HOST\":\"mailrelay.billing.svc.cluster.local\"}}'"],
    ["The Secret must be in the same namespace as the pod.", "Do not put the token in the Deployment."],
    ["kubectl get pods -n billing", "kubectl logs -n billing deploy/invoicer"], "Both invoicer pods are Ready.",
    ("Where must a Secret used by a pod live?", ["Any namespace", "The pod's namespace", "kube-system", "On the node"], 1,
     "References do not cross namespaces."))


KUBE_SERVICE = _kube(
    "resc-kube-service",
    "kubernetes-service-endpoints", "beginner", "A Service with no endpoints",
    "Match a Service's selector and target port to the pods behind it.",
    "A Service finds pods by their labels and forwards to a port on them.",
    "A switchboard that rings every desk wearing the right badge.",
    "Healthy pods are useless if the Service points at nothing.",
    ["selector | the labels a Service looks for", "endpoint | a ready pod address behind a Service",
     "port | what clients call", "targetPort | where the container listens"],
    "flowchart LR\n  client --> svc[\"Service tracking :8080\"] -->|selector app=tracking| p1[\"pod :9200\"]\n  svc --> p2[\"pod :9200\"]",
    ["selector | picks pods | Endpoints none", "targetPort | reaches the app | connection refused",
     "readiness | only ready pods listed | traffic to broken pods"],
    ["Endpoints none | compare selector with pod labels | fix the selector",
     "Endpoints listed but refused | compare targetPort with containerPort | fix targetPort",
     "Name not found | kubectl get svc in the namespace | use name.namespace"],
    "Check endpoints first for any service outage; it splits the problem in two.",
    ["kubectl describe service tracking -n shipping", "kubectl get pods -n shipping --show-labels"],
    "Endpoints is empty and the selector does not match the pod labels.",
    "Fix the Service", "Set the selector to app=tracking and the target port to the port named web.",
    ["kubectl patch service tracking -n shipping --type=merge -p "
     "'{\"spec\":{\"selector\":{\"app\":\"tracking\"},\"ports\":[{\"name\":\"web\",\"port\":8080,\"targetPort\":\"web\"}]}}'"],
    ["Change the Service, not the healthy Deployment.", "A named targetPort follows the container port."],
    ["kubectl get endpoints tracking -n shipping", "kubectl exec -n shipping deploy/toolbox -- curl -s http://tracking.shipping:8080/parcels"],
    "Two addresses are listed and the request returns parcels.",
    ("What decides which pods a Service sends to?", ["Pod names", "Label selector", "Node name", "Image tag"], 1,
     "Labels connect the two."))


KUBE_MEMORY = _kube(
    "resc-kube-memory",
    "kubernetes-resources-and-quota", "intermediate", "OOMKilled pods inside a namespace quota",
    "Raise a memory limit enough for the application while staying inside the ResourceQuota.",
    "A request reserves capacity, a limit caps use, and a quota caps the whole namespace.",
    "A travel budget: each trip has a ceiling and the department has a total.",
    "Too low and pods are killed; too high and new pods are refused.",
    ["request | what the scheduler reserves", "limit | the most a container may use", "ResourceQuota | namespace totals",
     "OOMKilled | ended for exceeding the memory limit"],
    "flowchart TB\n  quota[\"ResourceQuota media-budget\"] --> r1[\"replica 1 limit\"]\n  quota --> r2[\"replica 2 limit\"]\n  quota --> r3[\"replica 3 limit\"]",
    ["limit | stops runaway use | restarts with code 137", "quota | protects other teams | ReplicaSet cannot create pods",
     "rolling update | replaces pods | stalls when quota is exhausted"],
    ["Exit code 137 | kubectl describe pod | raise the memory limit",
     "New pods never appear | kubectl describe rs shows exceeded quota | lower the values",
     "Pending | scheduler events | lower the request"],
    "Measure the working set, then add headroom and check it against the quota.",
    ["kubectl describe pod -n media -l app=transcoder", "kubectl describe quota media-budget -n media"],
    "Last State shows OOMKilled, and the quota shows how much is left.",
    "Set request and limit", "Request 384Mi and limit 576Mi for transcoder.",
    ["kubectl set resources deployment transcoder -n media --requests=memory=384Mi --limits=memory=576Mi"],
    ["The service needs about 420Mi.", "Three replicas, plus one during the update, must fit the quota."],
    ["kubectl get pods -n media", "kubectl exec -n media deploy/toolbox -- curl -s http://transcoder.media/render"],
    "Three pods Running with no new restarts.",
    ("Which value does the scheduler use to place a pod?", ["Limit", "Request", "Quota", "Actual use"], 1,
     "Requests are reservations."))


KUBE_ROLLOUT = _kube(
    "resc-kube-rollout",
    "kubernetes-rollout-recovery", "intermediate", "A rolling update that cannot finish",
    "Read a stalled rollout and return to the last good revision without losing capacity.",
    "A Deployment replaces pods gradually and waits for each new one to become ready.",
    "Changing tyres one at a time and refusing to remove the next until the new one holds air.",
    "A stuck rollout blocks every later release.",
    ["revision | a stored version of the pod template", "maxSurge | extra pods allowed during an update",
     "maxUnavailable | pods allowed to be missing", "readiness | whether a pod may receive traffic"],
    "flowchart LR\n  dep[\"Deployment\"] --> old[\"old ReplicaSet: serving\"]\n  dep --> new[\"new ReplicaSet: not ready\"]",
    ["strategy | keeps capacity | outage during updates", "probes | gate progress | bad pods take traffic",
     "history | allows undo | manual reconstruction"],
    ["Rollout waits forever | kubectl rollout status and describe the new pod | undo or fix forward",
     "New pod restarts | probe paths in the template | match the new endpoints",
     "Undo has no effect | kubectl rollout history | pick the right revision"],
    "Roll back first to restore service, then fix the release calmly.",
    ["kubectl describe deployment search-api -n search", "kubectl get rs -n search",
     "kubectl rollout history deployment/search-api -n search"],
    "Three revisions exist, and only the ReplicaSet of revision 1 is ready: the release before this one never worked either.",
    "Return to the last revision that worked", "Undo the rollout to revision 1; a plain undo would only return to the other bad release.",
    ["kubectl rollout undo deployment/search-api -n search --to-revision=1"],
    ["The history shows which release each revision was.", "Do not delete the Deployment."],
    ["kubectl rollout status deployment/search-api -n search",
     "kubectl exec -n search deploy/toolbox -- curl -s http://search-api.search/q"],
    "The rollout reports success and the results come from 1.4.0.",
    ("Why did the old pods keep serving?",
     ["maxUnavailable 0 forbids removing them before new ones are ready", "They were cached", "DNS was slow", "Luck"], 0,
     "Capacity is protected by the strategy."))


KUBE_STORAGE = _kube(
    "resc-kube-storage",
    "kubernetes-persistent-storage", "intermediate", "A pod waiting for a volume that will never appear",
    "Recreate a claim with a storage class that exists and leave retained data alone.",
    "A pod asks for storage with a claim. The StorageClass decides who creates the volume.",
    "A request form that names a supplier: a misspelled supplier means no delivery.",
    "Stateful applications stay down until their claim is bound.",
    ["PersistentVolumeClaim | a request for storage", "StorageClass | how volumes are created", "access mode | how many nodes may mount it",
     "Retain | keep the data after the claim goes"],
    "flowchart LR\n  pod[\"wiki x2\"] --> pvc[\"claim wiki-pages\"] --> sc[\"StorageClass nfs-rwx\"] --> pv[\"new volume\"]\n  old[(\"wiki-2025-backup\")]",
    ["claim | binds pod to storage | pod Pending", "class | provisions | claim stays Pending", "reclaim policy | protects data | data deleted with the claim"],
    ["Claim Pending | kubectl describe pvc | fix class or access mode", "Cannot edit the claim | its spec is immutable | delete the unbound claim and recreate",
     "Old data gone | check reclaim policy first | never delete retained volumes casually"],
    "Know the reclaim policy before deleting anything about storage.",
    ["kubectl describe pvc wiki-pages -n wiki", "kubectl get storageclass", "kubectl get pv"],
    "The claim names a class that is not in the list.",
    "Recreate the claim", "Delete the unbound claim and apply one using nfs-rwx, the class that lets both replicas write.",
    ["kubectl delete pvc wiki-pages -n wiki",
     "kubectl apply -f - <<EOF\napiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: wiki-pages, namespace: wiki}\n"
     "spec:\n  accessModes: [ReadWriteMany]\n  storageClassName: nfs-rwx\n  resources: {requests: {storage: 5Gi}}\nEOF"],
    ["The claim is unbound, so deleting it loses nothing.", "Leave wiki-2025-backup alone."],
    ["kubectl get pvc -n wiki", "kubectl exec -n wiki deploy/toolbox -- curl -s http://wiki.wiki/pages"],
    "The claim is Bound and the wiki answers.",
    ("What creates the volume for a new claim?", ["The pod", "The StorageClass provisioner", "The Service", "The kubelet config"], 1,
     "Dynamic provisioning is driven by the class."))


KUBE_HPA = _kube(
    "resc-kube-hpa",
    "kubernetes-autoscaling", "advanced", "An autoscaler that shows unknown",
    "Give pods a CPU request and raise the ceiling so the HorizontalPodAutoscaler can work.",
    "The autoscaler compares CPU use with the request. With no request there is nothing to compare with.",
    "You cannot say a tank is half full without knowing its size.",
    "An autoscaler that silently does nothing is discovered during the sale.",
    ["HPA | changes the replica count", "utilisation | use as a percentage of the request", "maxReplicas | upper limit",
     "metrics server | supplies usage numbers"],
    "flowchart LR\n  ms[\"metrics server\"] --> hpa[\"HPA\"] -->|replicas| dep[\"Deployment ticketing\"]\n  req[\"cpu request\"] --> hpa",
    ["request | the denominator | target shows unknown", "maxReplicas | cost guard | load stays high", "metrics | input | no decisions"],
    ["unknown target | kubectl describe hpa | add CPU requests", "Stuck at maximum | condition mentions maximum | raise maxReplicas",
     "Flapping | watch events | adjust target or stabilisation"],
    "Test scaling before the traffic arrives.",
    ["kubectl get hpa -n events", "kubectl describe hpa ticketing -n events"], "The target is unknown and the conditions say why.",
    "Make autoscaling work", "Request 300m CPU and allow up to 12 replicas.",
    ["kubectl set resources deployment ticketing -n events --requests=cpu=300m",
     "kubectl patch hpa ticketing -n events --type=merge -p '{\"spec\":{\"maxReplicas\":12}}'"],
    ["The request changes the pod template, so pods are replaced.", "Re-read the HPA after the change."],
    ["kubectl get hpa ticketing -n events", "kubectl top pods -n events"], "The target shows a percentage and the replicas have grown.",
    ("A CPU utilisation target is a percentage of what?", ["The node", "The pod's request", "The limit", "The quota"], 1,
     "Without a request it cannot be computed."))


KUBE_NODE = _kube(
    "resc-kube-node",
    "kubernetes-node-not-ready", "advanced", "A node goes NotReady",
    "Follow a NotReady node down to its container runtime and restart services in the right order.",
    "Each node runs a kubelet that reports to the control plane. The kubelet needs a container runtime.",
    "A branch office that stops phoning in because its own power is off.",
    "Losing a node removes capacity and leaves pods hanging in Terminating.",
    ["kubelet | the agent on every node", "container runtime | runs the containers", "NotReady | the control plane stopped hearing from it",
     "Terminating | deletion waiting for the node to confirm"],
    "flowchart TB\n  cp[\"control plane\"] <-->|status| kubelet[\"kubelet on worker-1\"] --> runtime[\"containerd\"]",
    ["kubelet | reports and runs pods | node NotReady", "containerd | runs containers | kubelet cannot start",
     "control plane | reschedules | replacements never start"],
    ["NotReady | kubectl describe node | check kubelet over ssh", "kubelet will not stay up | journalctl -u kubelet | fix what it depends on",
     "Pods stuck Terminating | node still offline | restore the node before forcing deletion"],
    "Restore the node before force deleting pods; forcing can start a second copy of a stateful application.",
    ["kubectl get nodes", "kubectl describe node worker-1", "ssh worker-1 systemctl status kubelet"],
    "worker-1 is NotReady and its services are not healthy.",
    "Start the runtime, then the kubelet", "Start containerd on worker-1 and restart its kubelet.",
    ["ssh worker-1 systemctl start containerd", "ssh worker-1 systemctl restart kubelet"],
    ["The kubelet refuses to start while containerd is down.", "Use ssh worker-1 COMMAND."],
    ["kubectl get nodes", "kubectl get pods -A"], "worker-1 is Ready and nothing is Terminating.",
    ("Which must be running first?", ["kubelet", "containerd", "Ingress", "CoreDNS"], 1, "The kubelet depends on the runtime."),
    look_codes=(0, 3))


KUBE_DRAIN = _kube(
    "resc-kube-drain",
    "kubernetes-drain-with-disruption-budget", "production", "Patch a node without breaking a disruption budget",
    "Add capacity so a drain can respect a PodDisruptionBudget, then return the node.",
    "Draining moves pods away before maintenance. A disruption budget says how many must stay up.",
    "Closing one checkout lane only after opening another.",
    "Deleting the budget to finish a patch is how maintenance becomes an outage.",
    ["cordon | stop new pods on a node", "drain | cordon and evict", "PodDisruptionBudget | minimum that must stay available",
     "uncordon | allow scheduling again"],
    "flowchart LR\n  scale[\"scale sessions to 4\"] --> drain[\"drain worker-3\"] --> patch[\"patch\"] --> back[\"uncordon\"]",
    ["budget | protects service | an eviction takes the last copy", "DaemonSet flag | skips node agents | drain refuses",
     "uncordon | restores capacity | the node stays empty"],
    ["Cannot evict pod | kubectl get pdb | add replicas first", "DaemonSet-managed pods | drain message | use --ignore-daemonsets",
     "Local storage | emptyDir warning | accept only if the data is disposable"],
    "Patch one node at a time and wait for health between nodes.",
    ["kubectl get pdb -n store", "kubectl get pods -n store -o wide"], "The sessions budget allows no disruption at three replicas.",
    "Drain and restore", "Scale sessions to 4, drain worker-3, then uncordon it.",
    ["kubectl scale deployment/sessions -n store --replicas=4",
     "kubectl drain worker-3 --ignore-daemonsets --delete-emptydir-data", "kubectl uncordon worker-3"],
    ["Do not edit the budget.", "Uncordon after the maintenance."],
    ["kubectl get nodes", "kubectl get pdb -n store"], "The node is schedulable and sessions is healthy.",
    ("minAvailable 2 with 2 replicas means an eviction is", ["Allowed once", "Refused", "Delayed by an hour", "Forced"], 1,
     "No pod may be taken away."), minutes=25)


_ETCD = ("ssh cp-1 sudo ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt "
         "--cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key snapshot save "
         "/var/backups/etcd/before-sandbox.db")

KUBE_ETCD = _kube(
    "resc-kube-etcd",
    "kubernetes-etcd-snapshot", "production", "Snapshot etcd before a destructive change",
    "Take and check an etcd snapshot, then remove a retired namespace.",
    "etcd stores every object in the cluster. A snapshot is the copy you can restore from.",
    "Photographing a whiteboard before wiping it.",
    "Deleting a namespace deletes everything in it, with no undo.",
    ["etcd | the cluster's database", "snapshot | a point-in-time copy", "etcdctl | talks to a running etcd",
     "etcdutl | inspects snapshot files"],
    "flowchart LR\n  api[\"API server\"] <--> etcd[(\"etcd\")] -->|snapshot save| file[\"before-sandbox.db\"] --> check[\"snapshot status\"]",
    ["etcd | cluster state | the whole cluster forgets", "certificates | authenticate etcdctl | connection refused",
     "status check | proves the file | an unusable backup is trusted"],
    ["context deadline exceeded | endpoint and certificates | pass cacert, cert and key",
     "Snapshot missing later | where it was saved | it is on the node, not your terminal",
     "Wrong namespace removed | read the name twice | restore from the snapshot"],
    "A snapshot of etcd does not contain the data inside application volumes; back those up separately.",
    ["kubectl get namespaces", "kubectl get all -n sandbox"], "Read what will be removed.",
    "Snapshot, check, then delete", "Save the snapshot on cp-1, read its status and only then delete the sandbox namespace.",
    [_ETCD, "ssh cp-1 sudo etcdutl snapshot status /var/backups/etcd/before-sandbox.db -w table", "kubectl delete namespace sandbox"],
    ["etcdctl needs the three certificate options.", "billing must not be touched."],
    ["kubectl get namespaces", "kubectl get pods -n billing"], "sandbox is gone and billing is still running.",
    ("What does an etcd snapshot not include?", ["Deployments", "Secrets", "The files inside application volumes", "Services"], 2,
     "Volumes live outside etcd."))


KUBE_HELM = _kube(
    "resc-kube-helm",
    "kubernetes-helm-rollback", "production", "Recover from a bad Helm upgrade",
    "Read the release history and roll back through Helm so the record matches the cluster.",
    "Helm installs a set of objects as a release and remembers each revision.",
    "A document with version history: you restore a version, you do not retype it.",
    "Fixing objects by hand leaves the next upgrade with a surprise.",
    ["chart | packaged templates", "release | an installed chart", "revision | one upgrade or rollback",
     "rollback | a new revision made from an old one"],
    "flowchart LR\n  r1[\"revision 1 good\"] --> r2[\"revision 2 good\"] --> r3[\"revision 3 bad image\"] --> r4[\"revision 4 = rollback to 2\"]",
    ["history | shows what changed | guessing the last good state", "rollback | restores objects | drift from manual edits",
     "readiness | keeps old pods serving | users see the bad release"],
    ["ImagePullBackOff | kubectl describe pod | wrong tag, roll back", "Release and cluster differ | helm get manifest | repair through Helm",
     "Rollback target unsure | helm history | choose the last deployed revision"],
    "Pipelines should wait for the rollout and roll back automatically when it fails.",
    ["helm history storefront -n retail", "kubectl get pods -n retail"],
    "The latest revision is an upgrade and one pod cannot pull its image. Revision 2 is the last one that was good.",
    "Roll the release back", "Return storefront to revision 2.",
    ["helm rollback storefront 2 -n retail"],
    ["Use helm, not kubectl set image.", "helm history lists revision numbers."],
    ["helm history storefront -n retail", "kubectl exec -n retail deploy/toolbox -- curl -s http://storefront.retail/"],
    "A new revision is recorded as a rollback and the site answers.",
    ("After rolling back to an earlier revision, the history", ["Loses the bad revision", "Gains a new revision", "Is cleared", "Is unchanged"], 1,
     "Rollback is recorded as a new revision."))


LESSONS = (DOCKER_PORT, DOCKER_NETWORKS, DOCKER_VOLUME_OWNER, DOCKER_OOM, DOCKER_CONTAINERD, DOCKER_LOGS, DOCKER_ROLLBACK,
           DOCKER_RESTART, KUBE_CONFIG, KUBE_SERVICE, KUBE_MEMORY, KUBE_ROLLOUT, KUBE_STORAGE, KUBE_HPA, KUBE_NODE,
           KUBE_DRAIN, KUBE_ETCD, KUBE_HELM)
