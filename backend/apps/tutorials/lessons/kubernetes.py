"""Kubernetes: self-healing pods, Services, and a rollout that cannot pull its image."""
from __future__ import annotations

from apps.labs.provisioner.simulation.k8s_cluster import K8sDeployment, K8sPod

from .base import Lesson, quiz, run, task

_IMAGE = "nginx:1.26"
_BROKEN = "nginx:1.27-missing"
_STUCK = "web-7b9f4c-q8ws2"


def _cluster(env):
    return env.engine.cluster


def _pod(name: str, ip: str, image: str = _IMAGE, **kw) -> K8sPod:
    return K8sPod(name, image=image, labels={"app": "web"}, owner="web", ip=ip, **kw)


def _seed(env, pods: list, image: str = _IMAGE, **dep):
    c = _cluster(env)
    c.deployments = [K8sDeployment("web", replicas=3, ready=sum(p.status == "Running" for p in pods), image=image,
                                   selector={"app": "web"}, **dep)]
    c.pods = pods
    c.services = []


def _healthy(env) -> list:
    return [p for p in _cluster(env).pods if p.owner == "web" and p.status == "Running"]


# =========================================================================== 1: self-healing
_SICK = "web-5d8c6f-m4k7t"


def _heal_setup(env):
    _seed(env, [_pod("web-5d8c6f-2xq9p", "10.244.1.11"), _pod("web-5d8c6f-h7n3d", "10.244.1.12"),
                _pod(_SICK, "10.244.1.13", restarts=14,
                     events=["Warning Unhealthy: Liveness probe failed: HTTP probe failed with statuscode: 500"])])


def _replaced(env):
    if any(p.name == _SICK for p in _cluster(env).pods):
        return False, f"{_SICK} is still there."
    return len(_healthy(env)) == 3, "There are not three running web pods."


SELF_HEALING = Lesson(
    slug="kubernetes-pods-self-healing", tech="Kubernetes", title="Pods, deployments and self-healing", level="beginner", minutes=15,
    summary="Inspect pods, find the unhealthy one, delete it and watch Kubernetes replace it.",
    simple="You tell Kubernetes how many copies of a program you want. It keeps that number running, replacing any that disappear.",
    analogy="A shift manager with a rota for three people: when one goes home, another is called in.",
    why="You manage the desired state, not individual machines or processes.",
    words=(("pod", "the smallest unit: one or more containers together"), ("deployment", "says which image and how many pods"),
           ("node", "a machine that runs pods"), ("liveness probe", "a health check that restarts a container when it fails")),
    diagram="flowchart TD\n  d[\"Deployment web (replicas 3)\"] --> p1[\"pod\"]\n  d --> p2[\"pod\"]\n  d --> p3[\"pod\"]\n  p1 --> n[\"node worker-1\"]\n  p2 --> n\n  p3 --> n",
    parts=(("deployment", "keeps the desired count", "a dead pod stays dead"), ("pod", "runs the container", "no application"),
           ("node", "provides CPU and memory", "pods stay Pending")),
    failures=(("High RESTARTS count", "kubectl describe pod NAME", "read Events: usually a failing probe or a crash"),
              ("Pod Pending", "kubectl describe pod NAME", "no node can take it: resources, taints or volumes"),
              ("Deleted pod comes back", "kubectl get deploy", "that is the deployment working: change the deployment instead")),
    real_world="Deleting one bad pod is a mitigation. Still find out why it was failing.",
    setup=_heal_setup, sim_type="kubernetes",
    steps=(
        run("nodes", "Look at the cluster", "List the nodes, the deployment and the pods.",
            ["kubectl get nodes", "kubectl get deployments", "kubectl get pods -o wide"],
            [r"kubectl\s+get\s+(?:nodes?|no)\b", r"kubectl\s+get\s+deploy", r"kubectl\s+get\s+(?:pods?|po)\b"],
            how="One pod has a far higher RESTARTS number than its siblings."),
        run("describe", "Read its events", "Describe the pod that keeps restarting.", [f"kubectl describe pod {_SICK}"],
            [rf"kubectl\s+describe\s+(?:pods?|po)\s+{_SICK}"], how="Events show the liveness probe receiving HTTP 500."),
        task("replace", "Replace it", "Delete the unhealthy pod. Three healthy pods must remain.", _replaced,
             [f"kubectl delete pod {_SICK}"], ["kubectl delete pod NAME", "The deployment creates the replacement by itself."]),
        run("after", "Watch the result", "List the pods again.", ["kubectl get pods"], [r"kubectl\s+get\s+(?:pods?|po)\b"],
            how="A new name appears with 0 restarts; the count is still three."),
        quiz("quiz", "Check your understanding", "You delete a pod that belongs to a deployment with 3 replicas. What happens?",
             ["Two pods remain", "A new pod is created to restore three", "The deployment is deleted", "The node restarts"], 1,
             "The controller compares actual with desired and fills the gap."),
    ),
)

# =========================================================================== 2: services


def _svc_setup(env):
    _seed(env, [_pod("web-6f7d9b-a1b2c", "10.244.1.21"), _pod("web-6f7d9b-d3e4f", "10.244.1.22"), _pod("web-6f7d9b-g5h6j", "10.244.1.23")])


def _exposed(env):
    svc = _cluster(env).find_service("web")
    if not svc:
        return False, "There is no Service called web."
    if svc.port != 80:
        return False, "The Service does not listen on port 80."
    return bool(svc.endpoints), "The Service has no endpoints."


def _scaled(env):
    dep = _cluster(env).find_deployment("web")
    svc = _cluster(env).find_service("web")
    if not dep or dep.replicas != 2 or len(_healthy(env)) != 2:
        return False, "The deployment is not at exactly two running replicas."
    return bool(svc) and len(svc.endpoints) == 2, "The Service does not list two endpoints."


SERVICES = Lesson(
    slug="kubernetes-services", tech="Kubernetes", title="Give pods a stable address with a Service", level="intermediate", minutes=15,
    summary="Expose a deployment, read its endpoints and watch them follow a scale change.",
    simple="Pods come and go and their addresses change. A Service is one stable address that forwards to whichever matching pods are ready.",
    analogy="A company switchboard number: callers do not need to know who is on shift.",
    why="Other applications need something that does not change when pods are replaced.",
    words=(("Service", "stable name and address for a set of pods"), ("selector", "labels that decide which pods belong"),
           ("endpoints", "the pod addresses currently behind a Service"), ("ClusterIP", "reachable only inside the cluster")),
    diagram="flowchart LR\n  client[\"other pods\"] --> svc[\"Service web :80\"]\n  svc -->|selector app=web| a[\"pod\"]\n  svc --> b[\"pod\"]\n  svc --> c[\"pod\"]",
    parts=(("Service", "stable address", "clients break whenever a pod is replaced"), ("selector", "picks the pods", "no endpoints"),
           ("endpoints", "live targets", "connections are refused")),
    failures=(("Service has no endpoints", "kubectl describe svc NAME and compare the selector with pod labels", "fix the selector or the labels"),
              ("Connection refused with endpoints present", "check the targetPort", "it must match the port the container listens on"),
              ("Works inside, not from outside", "kubectl get svc", "ClusterIP is internal; use an Ingress or LoadBalancer")),
    real_world="Checking endpoints is the quickest way to tell a networking fault from an application fault.",
    setup=_svc_setup, sim_type="kubernetes",
    steps=(
        run("look", "Look at the pods", "List the pods with their addresses, and the Services.", ["kubectl get pods -o wide", "kubectl get svc"],
            [r"kubectl\s+get\s+(?:pods?|po)\b.*wide", r"kubectl\s+get\s+(?:svc|services?)\b"],
            how="Three pods with three addresses, and no Service in front of them."),
        task("expose", "Create the Service", "Expose the web deployment on port 80.", _exposed, ["kubectl expose deployment web --port=80"],
             ["kubectl expose deployment NAME --port=N"]),
        run("endpoints", "See what is behind it", "Show the endpoints of the Service.", ["kubectl get endpoints web"],
            [r"kubectl\s+get\s+(?:endpoints|ep)\b"], how="One address:port per ready pod."),
        task("scale", "Scale down", "Reduce the deployment to 2 replicas and confirm the Service follows.", _scaled,
             ["kubectl scale deployment web --replicas=2", "kubectl get endpoints web"], ["kubectl scale deployment NAME --replicas=N"]),
        quiz("quiz", "Check your understanding", "A Service shows no endpoints although pods are Running. What do you check first?",
             ["The node's disk", "That the Service selector matches the pod labels", "The image tag", "The cluster version"], 1,
             "Endpoints are chosen by label selector."),
    ),
)

# =========================================================================== 3: failed rollout


def _rollout_setup(env):
    events = [f"Warning Failed: Failed to pull image \"{_BROKEN}\": manifest unknown", "Warning BackOff: Back-off pulling image"]
    _seed(env, [_pod("web-5d8c6f-2xq9p", "10.244.1.11"), _pod("web-5d8c6f-h7n3d", "10.244.1.12"),
                _pod(_STUCK, "", image=_BROKEN, status="ImagePullBackOff", ready="0/1", events=events)],
          image=_BROKEN, revision=2, history=[{"revision": 1, "image": _IMAGE}])


def _recovered(env):
    dep = _cluster(env).find_deployment("web")
    pods = [p for p in _cluster(env).pods if p.owner == "web"]
    if "missing" in dep.image:
        return False, f"The deployment still asks for {dep.image}."
    if len(_healthy(env)) != 3 or len(pods) != 3 or any("missing" in p.image for p in pods):
        return False, "Not all three pods are running a good image."
    return True, ""


ROLLOUT = Lesson(
    slug="kubernetes-failed-rollout", tech="Kubernetes", title="Recover a rollout stuck in ImagePullBackOff", level="intermediate", minutes=15,
    summary="Find why an update is stuck, check the history and return to the version that worked.",
    simple="An update replaces pods a few at a time. If the new image cannot be fetched the update stops, and the old pods keep serving.",
    analogy="Changing tyres one by one and finding the new one does not fit: you put the old one back.",
    why="A mistyped tag is one of the most common causes of a failed release.",
    words=(("rollout", "replacing old pods with new ones"), ("ImagePullBackOff", "the image cannot be fetched; retries are slowing down"),
           ("revision", "a numbered version of the deployment"), ("undo", "return to the previous revision")),
    diagram="flowchart TD\n  d[\"Deployment revision 2\"] --> new[\"new pod: cannot pull image\"]\n  d --> old[\"2 old pods: still serving\"]\n  new -.undo.-> old",
    parts=(("image tag", "which version to run", "pods cannot start"), ("rolling update", "keeps old pods until new ones are ready", "a bad release takes everything down"),
           ("history", "what to go back to", "you must remember the old tag")),
    failures=(("ImagePullBackOff", "kubectl describe pod", "correct the image name or tag, or the pull secret"),
              ("Rollout never finishes", "kubectl rollout status", "find the pod that is not ready and read its events"),
              ("CrashLoopBackOff after a release", "kubectl logs", "the image pulls but the program fails: roll back and fix")),
    real_world="Roll back first to restore service, then correct the release in Git so the next deployment does not repeat it.",
    setup=_rollout_setup, sim_type="kubernetes",
    steps=(
        run("status", "Is the release finished?", "Check the rollout and the pods.", ["kubectl rollout status deployment/web", "kubectl get pods"],
            [r"kubectl\s+rollout\s+status\s+\S*web", r"kubectl\s+get\s+(?:pods?|po)\b"],
            how="Two pods still serve; one is stuck in ImagePullBackOff."),
        run("why", "Get the reason", "Describe the stuck pod.", [f"kubectl describe pod {_STUCK}"],
            [rf"kubectl\s+describe\s+(?:pods?|po)\s+{_STUCK}"], how="Events say the registry has no such image tag."),
        run("history", "What can you go back to?", "Show the revisions of the deployment.", ["kubectl rollout history deployment/web"],
            [r"kubectl\s+rollout\s+history\s+\S*web"], how="Revision 1 is the version that ran before."),
        task("undo", "Restore service", "Return the deployment to a working image so that all three pods run.", _recovered,
             ["kubectl rollout undo deployment/web"], ["kubectl rollout undo deployment/NAME"]),
        quiz("quiz", "Check your understanding", "Why did the site stay up during this failed release?",
             ["Kubernetes cached the image", "Old pods are kept until new ones become ready", "The Service retried the pull", "It did not stay up"], 1,
             "A rolling update only removes old pods as new ones pass readiness."),
    ),
)

LESSONS = (SELF_HEALING, SERVICES, ROLLOUT)
