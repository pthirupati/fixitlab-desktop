"""Docker and Kubernetes incident lessons on the graded labs' engines: diagnose, repair, verify.

The repair task passes only when every state check of the underlying lab passes."""
from __future__ import annotations

from .track_kit import lesson, see, task
from .util import all_tasks


def _incident(console, lab, slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures,
              real_world, look, look_how, fix_title, fix_say, fix, hints, verify, verify_how, quiz, look_codes=(0,),
              minutes=20):
    return lesson(
        slug, tech, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
        (see("look", "Collect the evidence", "Read the state before changing anything.", look, how=look_how, ok_codes=look_codes),
         task("repair", fix_title, fix_say, all_tasks(console), fix, hints),
         see("verify", "Prove the repair", "Check the result from the outside.", verify, how=verify_how)),
        quiz, consoles=((console, lab),), minutes=minutes)


def _docker(lab, *args, **kwargs):
    return _incident("dockerhost", lab, args[0], "Docker", *args[1:], **kwargs)


def _kube(lab, *args, **kwargs):
    return _incident("kube", lab, args[0], "Kubernetes", *args[1:], **kwargs)


# =========================================================================== Docker
DOCKER_PORT = _docker(
    "dock-port-already-allocated",
    "docker-publish-ports", "beginner", "Publish a port that is free and points at the application",
    "Find what holds a host port, then map a free one to the port the application really listens on.",
    "A container has its own network. -p HOST:CONTAINER opens one door on the host and leads it to one door in the container.",
    "A building's street number and the flat number inside it.",
    "Two services cannot share a host port, and a mapping to the wrong inside port looks like a broken application.",
    ["published port | a host port forwarded into a container", "container port | the port the application listens on",
     "EXPOSE | the image's note of which port it uses", "port conflict | two listeners asking for the same host port"],
    "flowchart LR\n  user[\"client\"] -->|8080| ui[\"report-ui\"]\n  user -->|8081| web[\"web container port 3000\"]",
    ["host port | the address clients use | the run command is refused", "container port | where the app listens | empty reply",
     "docker ps | shows the mapping | you guess instead of reading"],
    ["port is already allocated | ss -ltn and docker ps | choose a free host port",
     "Empty reply from server | docker inspect the image | map to the exposed port",
     "Works on the host only | look for 127.0.0.1 in docker ps | publish on 0.0.0.0 if others need it"],
    "Never stop someone else's service to free a port; pick another one and record it.",
    ["ss -ltn", "docker ps"], "8080 is already listening and docker ps shows that report-ui publishes it.",
    "Run web on a free port", "Remove the failed container and run web on host port 8081, mapped to port 3000.",
    ["docker rm web", "docker run -d --name web -p 8081:3000 acme/web:2.3"],
    ["The application listens on 3000, not 80.", "docker inspect acme/web:2.3 lists ExposedPorts."],
    ["curl localhost:8081", "curl localhost:8080"], "Both answer: the new service and the untouched report UI.",
    ("In -p 8081:3000, what is 3000?", ["The host port", "The port inside the container", "The container id", "A memory limit"], 1,
     "The order is host first, container second."))


DOCKER_NETWORKS = _docker(
    "dock-network-dns-isolation",
    "docker-network-isolation", "intermediate", "Name resolution and isolation with user-defined networks",
    "Give containers names they can resolve, and keep the web tier away from the database.",
    "Containers on a network you create can find each other by name. Containers on different networks cannot reach each other.",
    "Separate meeting rooms: people in one room can call each other by name, people in another cannot hear them.",
    "A flat network lets a compromised web server talk straight to the database.",
    ["bridge network | a private virtual switch on one host", "embedded DNS | name lookup on user-defined networks",
     "default bridge | the built-in network without name lookup", "network segmentation | only allowing the paths you need"],
    "flowchart LR\n  web --- frontend((\"frontend\")) --- api\n  api --- backend((\"backend\")) --- db",
    ["frontend network | web to api | web cannot call api by name", "backend network | api to db | api cannot resolve db",
     "disconnecting bridge | removes the side path | web can still reach db by address"],
    ["could not translate host name | docker logs and docker network inspect | put both containers on one user-defined network",
     "Web can reach the database | docker network inspect bridge | disconnect both from the default bridge",
     "api stays stopped | docker ps -a | start it after the networks exist"],
    "Draw the allowed paths first, then create one network per path.",
    ["docker logs api", "docker ps -a"], "api cannot translate the host name db and has exited.",
    "Separate the tiers", "Create frontend and backend networks, connect each container to what it needs, and start api.",
    ["docker network create frontend", "docker network create backend", "docker network connect frontend web",
     "docker network connect frontend api", "docker network connect backend api", "docker network connect backend db",
     "docker network disconnect bridge web", "docker network disconnect bridge db", "docker start api"],
    ["api is the only container on both networks.", "Leaving web and db on the default bridge keeps a path between them."],
    ["docker exec web curl -s http://api:8080/health", "docker network inspect backend"],
    "web reaches api by name, and backend lists only api and db.",
    ("Why does api need to be on two networks?",
     ["For speed", "It is the only allowed path between web and the database", "Docker requires two", "To save addresses"], 1,
     "The middle tier joins the two segments."), minutes=25)


DOCKER_VOLUME_OWNER = _docker(
    "dock-volume-permission-denied",
    "docker-volume-ownership", "intermediate", "A non-root container cannot write its volume",
    "Repair volume ownership from a throw-away container without losing data or running the service as root.",
    "A volume keeps files with numeric owners. The application's user must own what it writes.",
    "A locker assigned to one badge number: your badge must match.",
    "The quick fix, running as root, removes a protection you wanted.",
    ["named volume | storage managed by Docker", "uid | the numeric identity of a user",
     "helper container | a temporary container used for one repair", "PermissionError | the kernel refused the access"],
    "flowchart LR\n  helper[\"alpine helper (root)\"] -->|chown 10001| vol[(\"orders-data\")]\n  app[\"orders uid 10001\"] --> vol",
    ["volume | holds the data | orders lost if deleted", "ownership | lets uid 10001 write | the app exits at start",
     "USER in the image | keeps the app unprivileged | a compromise gets root"],
    ["PermissionError at start | docker logs | chown the volume to the app's uid",
     "Data missing after the fix | docker volume ls | mount the same volume name",
     "Fix lost on recreate | where the chown ran | change the volume, not the container layer"],
    "Record the uid an image runs as; storage teams need it for every new volume.",
    ["docker logs orders", "docker volume ls"], "The log shows a PermissionError under /var/lib/orders.",
    "Fix the owner and start", "Give the volume to uid and gid 10001 from a helper container, then start orders.",
    ["docker run --rm -v orders-data:/var/lib/orders alpine chown -R 10001:10001 /var/lib/orders", "docker start orders"],
    ["Use --rm so the helper leaves nothing behind.", "Do not add -u root to the service."],
    ["docker ps", "docker run --rm -v orders-data:/var/lib/orders alpine cat /var/lib/orders/orders.db"],
    "orders is Up and the file still has its original records.",
    ("Why not run the service as root?",
     ["It is slower", "It gives a compromised service far more power", "Volumes forbid it", "It deletes data"], 1,
     "Fix the ownership, keep the low privilege."))


DOCKER_OOM = _docker(
    "dock-oom-killed-memory-limit",
    "docker-memory-limits", "intermediate", "A container killed for using too much memory",
    "Confirm an out-of-memory kill and raise the limit within the host's budget.",
    "A memory limit is a ceiling. A process that goes over it is killed by the kernel.",
    "A lift with a weight limit that stops the moment it is exceeded.",
    "Restart loops waste the whole day when nobody reads why the process died.",
    ["memory limit | the most a container may use", "OOM killer | the kernel ending a process to free memory",
     "exit code 137 | ended by signal 9", "restart policy | what Docker does after an exit"],
    "flowchart LR\n  app[\"reports\"] -->|over 128m| killer[\"kernel OOM killer\"] --> exit[\"exit 137\"] --> policy[\"restart\"] --> app",
    ["limit | protects neighbours | one service starves the host", "swap limit | total with swap | an update is refused",
     "host budget | sum of all limits | the host runs out of memory"],
    ["Restarting again and again | docker inspect State.OOMKilled | raise the limit or reduce memory use",
     "Update refused | compare memory and memory-swap | set both together",
     "Neighbours slow | docker stats | keep the sum of limits within the host"],
    "Size limits from the measured working set, not from a round number.",
    ["docker inspect -f '{{.State.OOMKilled}}' reports", "docker ps"], "The first command prints true.",
    "Raise the limit and let it settle", "Give reports 512 MB (1 GB with swap) and wait for the restart policy to bring it up.",
    ["docker update -m 512m --memory-swap 1g reports", "sleep 20"],
    ["docker update changes limits on an existing container.", "Do not shrink the neighbours."],
    ["docker ps", "docker stats --no-stream"], "reports stays Up and its usage is below the new limit.",
    ("What does exit code 137 mean?", ["Normal exit", "Killed with signal 9, often out of memory", "Image missing", "Port in use"], 1,
     "128 plus signal 9."))


DOCKER_CONTAINERD = _docker(
    "dock-containerd-stopped",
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
    ["docker start invoices", "systemctl status containerd"],
    "The start fails naming containerd, and the unit is not active.",
    "Repair the runtime", "Enable and start containerd, then start invoices.",
    ["sudo systemctl enable --now containerd", "docker start invoices"],
    ["enable --now does both steps.", "web must be left alone."],
    ["systemctl is-enabled containerd", "curl http://localhost:8081/health"], "enabled, and the service answers.",
    ("Which component actually creates the container process?", ["The docker CLI", "containerd", "The registry", "compose"], 1,
     "dockerd delegates to containerd."), look_codes=(0, 1, 3))


DOCKER_LOGS = _docker(
    "dock-logging-unbounded-disk",
    "docker-log-rotation", "advanced", "A container log fills the host disk",
    "Find the log that ate the disk and recreate the service with rotation.",
    "Docker keeps what a container prints. Without a limit that file grows until the disk is full.",
    "A bin that nobody ever empties.",
    "A full disk stops every container on the host, not only the noisy one.",
    ["logging driver | where container output goes", "max-size | size at which a log file is rotated",
     "max-file | how many rotated files are kept", "recreate | remove and run again with new options"],
    "flowchart LR\n  app[\"edge output\"] --> log[\"json log file\"] --> disk[\"host disk\"]\n  rot[\"max-size and max-file\"] --> log",
    ["rotation | bounds log space | the disk fills", "inspect | records current settings | the new container loses one",
     "named volume | keeps the cache | data lost on recreate"],
    ["Disk nearly full, images small | du on the containers directory | look at the json log files",
     "Options will not apply | log options are fixed at creation | recreate the container",
     "Service changed after recreate | compare docker inspect | repeat every option"],
    "Set default log limits in daemon.json so new containers are safe from the start.",
    ["df -h", "docker inspect edge"], "The disk is 93% full; note the environment, volume, port and restart policy of edge.",
    "Recreate with bounded logs", "Run edge again with the same settings plus a 50 MB, three-file log limit.",
    ["docker rm -f edge",
     "docker run -d --name edge --restart unless-stopped -p 8443:8443 -e UPSTREAM=api.internal:8443 -v edge-cache:/var/cache/edge "
     "--log-opt max-size=50m --log-opt max-file=3 acme/edge:3.0"],
    ["Removing the old container removes its log file.", "Keep the edge-cache volume."],
    ["df -h", "curl localhost:8443"], "The disk is well below 75% and edge answers.",
    ("Why must the container be recreated?",
     ["Docker restarts are slow", "Log options are fixed when a container is created", "The image is wrong", "Volumes require it"], 1,
     "An existing container keeps its log configuration."))


DOCKER_ROLLBACK = _docker(
    "dock-rollback-bad-release",
    "docker-rollback-release", "production", "Roll back a bad release with the same settings",
    "Read the crash, record the runtime configuration and recreate the service on the previous image.",
    "A rollback is the old image run with exactly the same options.",
    "Swapping back the old part without rewiring anything around it.",
    "A rollback that forgets one option creates a second incident.",
    ["image tag | a named version", "runtime configuration | env, ports, volumes, network, limits and policy",
     "crash loop | start, fail, restart", "rollback | return to the last good version"],
    "flowchart LR\n  bad[\"orders:2.1 exits\"] --> inspect[\"record options\"] --> old[\"run orders:2.0 with them\"] --> vol[(\"orders-data\")]",
    ["docker inspect | source of truth for options | settings guessed", "named volume | orders data | data loss if removed",
     "health request | proves service | a silent failure ships"],
    ["FATAL missing setting | docker logs | roll back, then fix the release",
     "Service up but unreachable | compare ports and network | recreate with the recorded values",
     "Empty data | docker volume ls | mount the original volume"],
    "Keep the run options in a compose file or pipeline so rollback is one change of tag.",
    ["docker logs orders", "docker inspect orders"], "The log names a missing setting; inspect lists every option to repeat.",
    "Recreate on 2.0", "Replace orders with acme/orders:2.0 using the same network, port, env, volume, policy, memory and label.",
    ["docker rm -f orders",
     "docker run -d --name orders --network backend -p 8094:8094 -e DB_HOST=db -e LOG_LEVEL=info -v orders-data:/var/lib/orders "
     "--restart unless-stopped --memory 256m -l tier=app acme/orders:2.0"],
    ["Never remove the orders-data volume.", "Copy each option from docker inspect."],
    ["docker ps", "curl http://localhost:8094/health"], "orders is Up on 2.0 and the health request answers.",
    ("What must stay identical in a rollback?",
     ["Only the name", "The runtime options and data volume", "The image tag", "The container id"], 1,
     "Only the image version changes."), minutes=25)


DOCKER_RESTART = _docker(
    "dock-restart-policy-daemon-restart",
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
    ["docker ps -a", "docker logs batch"], "batch is restarting and its log says which BATCH_MODE values are accepted.",
    "Set policies and prove them",
    "Give queue a policy, recreate batch with a valid mode and a retry limit, restart the daemon and start batch.",
    ["docker update --restart unless-stopped queue", "docker rm -f batch",
     "docker run -d --name batch --restart on-failure:5 -e BATCH_MODE=incremental acme/batch:1.0",
     "sudo systemctl restart docker", "docker start batch"],
    ["docker update changes a policy without recreating.", "on-failure containers are not started by a daemon restart."],
    ["docker ps", "docker inspect -f '{{.RestartCount}}' batch"], "queue returned by itself and batch is not looping.",
    ("Which policy respects a manual docker stop across a daemon restart?", ["always", "unless-stopped", "no", "none of them"], 1,
     "always starts it again after the daemon restarts."))


# =========================================================================== Kubernetes
KUBE_CONFIG = _kube(
    "k8s-crashloop-missing-env",
    "kubernetes-configmaps-and-secrets", "beginner", "A pod that cannot start without its configuration",
    "Supply a missing Secret and correct a ConfigMap so the application starts.",
    "Settings live in ConfigMaps, passwords in Secrets, and the pod asks for them by name and key.",
    "A recipe that lists ingredients: if one is missing from the shelf, cooking cannot begin.",
    "A wrong key name stops every replica at once.",
    ["ConfigMap | non-secret settings", "Secret | sensitive values", "key reference | which entry a variable reads",
     "CrashLoopBackOff | repeated failure with growing delay"],
    "flowchart LR\n  cm[\"ConfigMap orders-config\"] --> pod[\"orders pod env\"]\n  sec[\"Secret orders-db\"] --> pod --> db[\"postgres service\"]",
    ["ConfigMap | settings | config error or wrong host", "Secret | password | container cannot be created",
     "events | say what is missing | you debug the wrong thing"],
    ["CreateContainerConfigError | kubectl describe pod | create the missing key or object",
     "Starts then exits | kubectl logs | correct the value",
     "Change has no effect | env is read at start | restart or roll the pods"],
    "Keep configuration per environment in version control, and Secrets in a secret store.",
    ["kubectl get pods -n shop", "kubectl describe pod -n shop -l app=orders"], "The events name what cannot be found.",
    "Supply the configuration", "Create the orders-db Secret and point DB_HOST at the postgres service.",
    ["kubectl create secret generic orders-db -n shop --from-literal=password=lab-only-pass",
     "kubectl patch configmap orders-config -n shop --type=merge -p '{\"data\":{\"DB_HOST\":\"postgres.shop.svc.cluster.local\"}}'"],
    ["The Secret must be in the same namespace as the pod.", "Do not put the password in the Deployment."],
    ["kubectl get pods -n shop", "kubectl logs -n shop deploy/orders"], "Both orders pods are Ready.",
    ("Where must a Secret used by a pod live?", ["Any namespace", "The pod's namespace", "kube-system", "On the node"], 1,
     "References do not cross namespaces."))


KUBE_SERVICE = _kube(
    "k8s-service-selector-typo",
    "kubernetes-service-endpoints", "beginner", "A Service with no endpoints",
    "Match a Service's selector and target port to the pods behind it.",
    "A Service finds pods by their labels and forwards to a port on them.",
    "A switchboard that rings every desk wearing the right badge.",
    "Healthy pods are useless if the Service points at nothing.",
    ["selector | the labels a Service looks for", "endpoint | a ready pod address behind a Service",
     "port | what clients call", "targetPort | where the container listens"],
    "flowchart LR\n  client --> svc[\"Service inventory :80\"] -->|selector app=inventory| p1[\"pod :8086\"]\n  svc --> p2[\"pod :8086\"]",
    ["selector | picks pods | Endpoints none", "targetPort | reaches the app | connection refused",
     "readiness | only ready pods listed | traffic to broken pods"],
    ["Endpoints none | compare selector with pod labels | fix the selector",
     "Endpoints listed but refused | compare targetPort with containerPort | fix targetPort",
     "Name not found | kubectl get svc in the namespace | use name.namespace"],
    "Check endpoints first for any service outage; it splits the problem in two.",
    ["kubectl describe service inventory -n shop", "kubectl get pods -n shop --show-labels"],
    "Endpoints is empty and the selector does not match the pod labels.",
    "Fix the Service", "Set the selector to app=inventory and the target port to the port named http.",
    ["kubectl patch service inventory -n shop --type=merge -p "
     "'{\"spec\":{\"selector\":{\"app\":\"inventory\"},\"ports\":[{\"name\":\"http\",\"port\":80,\"targetPort\":\"http\"}]}}'"],
    ["Change the Service, not the healthy Deployment.", "A named targetPort follows the container port."],
    ["kubectl get endpoints inventory -n shop", "kubectl exec -n shop deploy/toolbox -- curl -s http://inventory.shop/items"],
    "Two addresses are listed and the request returns items.",
    ("What decides which pods a Service sends to?", ["Pod names", "Label selector", "Node name", "Image tag"], 1,
     "Labels connect the two."))


KUBE_MEMORY = _kube(
    "k8s-pod-oomkilled-limit",
    "kubernetes-resources-and-quota", "intermediate", "OOMKilled pods inside a namespace quota",
    "Raise a memory limit enough for the application while staying inside the ResourceQuota.",
    "A request reserves capacity, a limit caps use, and a quota caps the whole namespace.",
    "A travel budget: each trip has a ceiling and the department has a total.",
    "Too low and pods are killed; too high and new pods are refused.",
    ["request | what the scheduler reserves", "limit | the most a container may use", "ResourceQuota | namespace totals",
     "OOMKilled | ended for exceeding the memory limit"],
    "flowchart TB\n  quota[\"ResourceQuota shop\"] --> r1[\"replica 1 limit\"]\n  quota --> r2[\"replica 2 limit\"]\n  quota --> r3[\"replica 3 limit\"]",
    ["limit | stops runaway use | restarts with code 137", "quota | protects other teams | ReplicaSet cannot create pods",
     "rolling update | replaces pods | stalls when quota is exhausted"],
    ["Exit code 137 | kubectl describe pod | raise the memory limit",
     "New pods never appear | kubectl describe rs shows exceeded quota | lower the values",
     "Pending | scheduler events | lower the request"],
    "Measure the working set, then add headroom and check it against the quota.",
    ["kubectl describe pod -n shop -l app=thumbnailer", "kubectl describe quota compute -n shop"],
    "Last State shows OOMKilled, and the quota shows how much is left.",
    "Set request and limit", "Request 256Mi and limit 512Mi for thumbnailer.",
    ["kubectl set resources deployment thumbnailer -n shop --requests=memory=256Mi --limits=memory=512Mi"],
    ["The service needs about 300Mi.", "Three replicas must fit the quota."],
    ["kubectl get pods -n shop", "kubectl exec -n shop deploy/toolbox -- curl -s http://thumbnailer.shop/resize"],
    "Three pods Running with no new restarts.",
    ("Which value does the scheduler use to place a pod?", ["Limit", "Request", "Quota", "Actual use"], 1,
     "Requests are reservations."))


KUBE_ROLLOUT = _kube(
    "k8s-rollout-stuck-maxunavailable",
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
    ["kubectl describe deployment checkout -n shop", "kubectl get rs -n shop", "kubectl rollout history deployment/checkout -n shop"],
    "Two ReplicaSets exist and only the old one is ready.",
    "Return to the last good revision", "Undo the rollout.",
    ["kubectl rollout undo deployment/checkout -n shop"],
    ["The old revision still has working probes.", "Do not delete the Deployment."],
    ["kubectl rollout status deployment/checkout -n shop",
     "kubectl exec -n shop deploy/toolbox -- curl -s http://checkout.shop/cart"],
    "The rollout reports success and the cart answers.",
    ("Why did the old pods keep serving?",
     ["maxUnavailable 0 forbids removing them before new ones are ready", "They were cached", "DNS was slow", "Luck"], 0,
     "Capacity is protected by the strategy."))


KUBE_STORAGE = _kube(
    "k8s-pvc-missing-storageclass",
    "kubernetes-persistent-storage", "intermediate", "A pod waiting for a volume that will never appear",
    "Recreate a claim with a storage class that exists and leave retained data alone.",
    "A pod asks for storage with a claim. The StorageClass decides who creates the volume.",
    "A request form that names a supplier: a misspelled supplier means no delivery.",
    "Stateful applications stay down until their claim is bound.",
    ["PersistentVolumeClaim | a request for storage", "StorageClass | how volumes are created", "access mode | how many nodes may mount it",
     "Retain | keep the data after the claim goes"],
    "flowchart LR\n  pod[\"ledger\"] --> pvc[\"claim ledger-data\"] --> sc[\"StorageClass fast-ssd\"] --> pv[\"new volume\"]\n  old[(\"ledger-archive\")]",
    ["claim | binds pod to storage | pod Pending", "class | provisions | claim stays Pending", "reclaim policy | protects data | data deleted with the claim"],
    ["Claim Pending | kubectl describe pvc | fix class or access mode", "Cannot edit the claim | its spec is immutable | delete the unbound claim and recreate",
     "Old data gone | check reclaim policy first | never delete retained volumes casually"],
    "Know the reclaim policy before deleting anything about storage.",
    ["kubectl describe pvc ledger-data -n shop", "kubectl get storageclass", "kubectl get pv"],
    "The claim names a class that is not in the list.",
    "Recreate the claim", "Delete the unbound claim and apply one using fast-ssd and ReadWriteOnce.",
    ["kubectl delete pvc ledger-data -n shop",
     "kubectl apply -f - <<EOF\napiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: ledger-data, namespace: shop}\n"
     "spec:\n  accessModes: [ReadWriteOnce]\n  storageClassName: fast-ssd\n  resources: {requests: {storage: 20Gi}}\nEOF"],
    ["The claim is unbound, so deleting it loses nothing.", "Leave ledger-archive alone."],
    ["kubectl get pvc -n shop", "kubectl exec -n shop deploy/toolbox -- curl -s http://ledger.shop/entries"],
    "The claim is Bound and the ledger answers.",
    ("What creates the volume for a new claim?", ["The pod", "The StorageClass provisioner", "The Service", "The kubelet config"], 1,
     "Dynamic provisioning is driven by the class."))


KUBE_HPA = _kube(
    "k8s-hpa-missing-requests",
    "kubernetes-autoscaling", "advanced", "An autoscaler that shows unknown",
    "Give pods a CPU request and raise the ceiling so the HorizontalPodAutoscaler can work.",
    "The autoscaler compares CPU use with the request. With no request there is nothing to compare with.",
    "You cannot say a tank is half full without knowing its size.",
    "An autoscaler that silently does nothing is discovered during the sale.",
    ["HPA | changes the replica count", "utilisation | use as a percentage of the request", "maxReplicas | upper limit",
     "metrics server | supplies usage numbers"],
    "flowchart LR\n  ms[\"metrics server\"] --> hpa[\"HPA\"] -->|replicas| dep[\"Deployment web\"]\n  req[\"cpu request\"] --> hpa",
    ["request | the denominator | target shows unknown", "maxReplicas | cost guard | load stays high", "metrics | input | no decisions"],
    ["unknown target | kubectl describe hpa | add CPU requests", "Stuck at maximum | condition mentions maximum | raise maxReplicas",
     "Flapping | watch events | adjust target or stabilisation"],
    "Test scaling before the traffic arrives.",
    ["kubectl get hpa -n shop", "kubectl describe hpa web -n shop"], "The target is unknown and the conditions say why.",
    "Make autoscaling work", "Request 250m CPU and allow up to 10 replicas.",
    ["kubectl set resources deployment web -n shop --requests=cpu=250m",
     "kubectl patch hpa web -n shop --type=merge -p '{\"spec\":{\"maxReplicas\":10}}'"],
    ["The request changes the pod template, so pods are replaced.", "Re-read the HPA after the change."],
    ["kubectl get hpa web -n shop", "kubectl top pods -n shop"], "The target shows a percentage and the replicas have grown.",
    ("A CPU utilisation target is a percentage of what?", ["The node", "The pod's request", "The limit", "The quota"], 1,
     "Without a request it cannot be computed."))


KUBE_NODE = _kube(
    "k8s-node-notready-kubelet",
    "kubernetes-node-not-ready", "advanced", "A node goes NotReady",
    "Follow a NotReady node down to its container runtime and restart services in the right order.",
    "Each node runs a kubelet that reports to the control plane. The kubelet needs a container runtime.",
    "A branch office that stops phoning in because its own power is off.",
    "Losing a node removes capacity and leaves pods hanging in Terminating.",
    ["kubelet | the agent on every node", "container runtime | runs the containers", "NotReady | the control plane stopped hearing from it",
     "Terminating | deletion waiting for the node to confirm"],
    "flowchart TB\n  cp[\"control plane\"] <-->|status| kubelet[\"kubelet on worker-3\"] --> runtime[\"containerd\"]",
    ["kubelet | reports and runs pods | node NotReady", "containerd | runs containers | kubelet cannot start",
     "control plane | reschedules | replacements never start"],
    ["NotReady | kubectl describe node | check kubelet over ssh", "kubelet will not stay up | journalctl -u kubelet | fix what it depends on",
     "Pods stuck Terminating | node still offline | restore the node before forcing deletion"],
    "Restore the node before force deleting pods; forcing can start a second copy of a stateful application.",
    ["kubectl get nodes", "kubectl describe node worker-3", "ssh worker-3 systemctl status kubelet"],
    "worker-3 is NotReady and its services are not healthy.",
    "Start the runtime, then the kubelet", "Start containerd on worker-3 and restart its kubelet.",
    ["ssh worker-3 systemctl start containerd", "ssh worker-3 systemctl restart kubelet"],
    ["The kubelet refuses to start while containerd is down.", "Use ssh worker-3 COMMAND."],
    ["kubectl get nodes", "kubectl get pods -A"], "worker-3 is Ready and nothing is Terminating.",
    ("Which must be running first?", ["kubelet", "containerd", "Ingress", "CoreDNS"], 1, "The kubelet depends on the runtime."),
    look_codes=(0, 3))


KUBE_DRAIN = _kube(
    "k8s-node-drain-blocked",
    "kubernetes-drain-with-disruption-budget", "production", "Patch a node without breaking a disruption budget",
    "Add capacity so a drain can respect a PodDisruptionBudget, then return the node.",
    "Draining moves pods away before maintenance. A disruption budget says how many must stay up.",
    "Closing one checkout lane only after opening another.",
    "Deleting the budget to finish a patch is how maintenance becomes an outage.",
    ["cordon | stop new pods on a node", "drain | cordon and evict", "PodDisruptionBudget | minimum that must stay available",
     "uncordon | allow scheduling again"],
    "flowchart LR\n  scale[\"scale cache to 3\"] --> drain[\"drain worker-2\"] --> patch[\"patch\"] --> back[\"uncordon\"]",
    ["budget | protects service | an eviction takes the last copy", "DaemonSet flag | skips node agents | drain refuses",
     "uncordon | restores capacity | the node stays empty"],
    ["Cannot evict pod | kubectl get pdb | add replicas first", "DaemonSet-managed pods | drain message | use --ignore-daemonsets",
     "Local storage | emptyDir warning | accept only if the data is disposable"],
    "Patch one node at a time and wait for health between nodes.",
    ["kubectl get pdb -n shop", "kubectl get pods -n shop -o wide"], "The cache budget allows no disruption at two replicas.",
    "Drain and restore", "Scale cache to 3, drain worker-2, then uncordon it.",
    ["kubectl scale deployment/cache -n shop --replicas=3",
     "kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data", "kubectl uncordon worker-2"],
    ["Do not edit the budget.", "Uncordon after the maintenance."],
    ["kubectl get nodes", "kubectl get pdb -n shop"], "The node is schedulable and the cache is healthy.",
    ("minAvailable 2 with 2 replicas means an eviction is", ["Allowed once", "Refused", "Delayed by an hour", "Forced"], 1,
     "No pod may be taken away."), minutes=25)


_ETCD = ("ssh cp-1 sudo ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt "
         "--cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key snapshot save "
         "/var/backups/etcd/pre-cleanup.db")

KUBE_ETCD = _kube(
    "k8s-etcd-backup-before-change",
    "kubernetes-etcd-snapshot", "production", "Snapshot etcd before a destructive change",
    "Take and check an etcd snapshot, then remove a retired namespace.",
    "etcd stores every object in the cluster. A snapshot is the copy you can restore from.",
    "Photographing a whiteboard before wiping it.",
    "Deleting a namespace deletes everything in it, with no undo.",
    ["etcd | the cluster's database", "snapshot | a point-in-time copy", "etcdctl | talks to a running etcd",
     "etcdutl | inspects snapshot files"],
    "flowchart LR\n  api[\"API server\"] <--> etcd[(\"etcd\")] -->|snapshot save| file[\"pre-cleanup.db\"] --> check[\"snapshot status\"]",
    ["etcd | cluster state | the whole cluster forgets", "certificates | authenticate etcdctl | connection refused",
     "status check | proves the file | an unusable backup is trusted"],
    ["context deadline exceeded | endpoint and certificates | pass cacert, cert and key",
     "Snapshot missing later | where it was saved | it is on the node, not your terminal",
     "Wrong namespace removed | read the name twice | restore from the snapshot"],
    "A snapshot of etcd does not contain the data inside application volumes; back those up separately.",
    ["kubectl get namespaces", "kubectl get all -n legacy"], "Read what will be removed.",
    "Snapshot, check, then delete", "Save the snapshot on cp-1, read its status and only then delete the legacy namespace.",
    [_ETCD, "ssh cp-1 sudo etcdutl snapshot status /var/backups/etcd/pre-cleanup.db", "kubectl delete namespace legacy"],
    ["etcdctl needs the three certificate options.", "payments must not be touched."],
    ["kubectl get namespaces", "kubectl get pods -n payments"], "legacy is gone and payments is still running.",
    ("What does an etcd snapshot not include?", ["Deployments", "Secrets", "The files inside application volumes", "Services"], 2,
     "Volumes live outside etcd."))


KUBE_HELM = _kube(
    "k8s-helm-bad-upgrade-rollback",
    "kubernetes-helm-rollback", "production", "Recover from a bad Helm upgrade",
    "Read the release history and roll back through Helm so the record matches the cluster.",
    "Helm installs a set of objects as a release and remembers each revision.",
    "A document with version history: you restore a version, you do not retype it.",
    "Fixing objects by hand leaves the next upgrade with a surprise.",
    ["chart | packaged templates", "release | an installed chart", "revision | one upgrade or rollback",
     "rollback | a new revision made from an old one"],
    "flowchart LR\n  r1[\"revision 1 good\"] --> r2[\"revision 2 bad image\"] --> r3[\"revision 3 = rollback to 1\"]",
    ["history | shows what changed | guessing the last good state", "rollback | restores objects | drift from manual edits",
     "readiness | keeps old pods serving | users see the bad release"],
    ["ImagePullBackOff | kubectl describe pod | wrong tag, roll back", "Release and cluster differ | helm get manifest | repair through Helm",
     "Rollback target unsure | helm history | choose the last deployed revision"],
    "Pipelines should wait for the rollout and roll back automatically when it fails.",
    ["helm history web -n shop", "kubectl get pods -n shop"], "The latest revision is the upgrade and one pod cannot pull its image.",
    "Roll the release back", "Return web to revision 1.",
    ["helm rollback web 1 -n shop"],
    ["Use helm, not kubectl set image.", "helm history lists revision numbers."],
    ["helm history web -n shop", "kubectl exec -n shop deploy/toolbox -- curl -s http://web.shop/"],
    "A new revision is recorded as a rollback and the site answers.",
    ("After rolling back to revision 1, the history", ["Loses revision 2", "Gains a new revision", "Is cleared", "Is unchanged"], 1,
     "Rollback is recorded as a new revision."))


LESSONS = (DOCKER_PORT, DOCKER_NETWORKS, DOCKER_VOLUME_OWNER, DOCKER_OOM, DOCKER_CONTAINERD, DOCKER_LOGS, DOCKER_ROLLBACK,
           DOCKER_RESTART, KUBE_CONFIG, KUBE_SERVICE, KUBE_MEMORY, KUBE_ROLLOUT, KUBE_STORAGE, KUBE_HPA, KUBE_NODE,
           KUBE_DRAIN, KUBE_ETCD, KUBE_HELM)
