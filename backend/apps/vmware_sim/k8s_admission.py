"""Pod Security Admission: the `pod-security.kubernetes.io/enforce` namespace label checked at pod creation against the
baseline and restricted Pod Security Standards (kubernetes.io/docs/concepts/security/pod-security-standards/).
Only `enforce` is modelled (no warn or audit modes, no version pinning, no sysctl/AppArmor/SELinux checks)."""
from __future__ import annotations

from . import k8s_model as M

ENFORCE = "pod-security.kubernetes.io/enforce"
_BASE_CAPS = {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "SETFCAP",
              "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
_RESTRICTED_VOLUMES = {"configMap", "csi", "downwardAPI", "emptyDir", "ephemeral", "persistentVolumeClaim", "projected", "secret"}


def violations(level: str, spec: dict) -> list[str]:
    if level not in ("baseline", "restricted"):
        return []
    out: list[str] = []
    containers = list(spec.get("initContainers") or []) + list(spec.get("containers") or [])
    psc = spec.get("securityContext") or {}
    sc = lambda c: c.get("securityContext") or {}  # noqa: E731

    def names(bad) -> str:
        return ", ".join(f'"{c.get("name", "")}"' for c in containers if bad(c))

    def check(bad, title: str, advice: str) -> None:
        who = names(bad)
        if who:
            out.append(f"{title} (container {who} {advice})")

    hosts = [f"{k}=true" for k in ("hostNetwork", "hostPID", "hostIPC") if spec.get(k)]
    if hosts:
        out.append(f"host namespaces ({', '.join(hosts)})")
    check(lambda c: sc(c).get("privileged"), "privileged", "must not set securityContext.privileged=true")
    check(lambda c: any(p.get("hostPort") for p in c.get("ports") or []), "hostPort", "uses hostPort")
    check(lambda c: set((sc(c).get("capabilities") or {}).get("add") or []) - (_BASE_CAPS if level == "baseline" else {"NET_BIND_SERVICE"}),
          "non-default capabilities", "must not add those capabilities")
    check(lambda c: (sc(c).get("seccompProfile") or psc.get("seccompProfile") or {}).get("type") == "Unconfined",
          "seccompProfile", "must not set securityContext.seccompProfile.type to Unconfined")
    volumes = spec.get("volumes") or []
    host_paths = [v.get("name", "") for v in volumes if "hostPath" in v]
    if host_paths:
        out.append("hostPath volumes (volume " + ", ".join(f'"{n}"' for n in host_paths) + ")")
    if level == "baseline":
        return out
    other = [v.get("name", "") for v in volumes if set(v) - {"name"} - _RESTRICTED_VOLUMES and "hostPath" not in v]
    if other:
        out.append("restricted volume types (volume " + ", ".join(f'"{n}"' for n in other) + ")")
    check(lambda c: sc(c).get("allowPrivilegeEscalation") is not False, "allowPrivilegeEscalation != false",
          "must set securityContext.allowPrivilegeEscalation=false")
    check(lambda c: "ALL" not in ((sc(c).get("capabilities") or {}).get("drop") or []), "unrestricted capabilities",
          'must set securityContext.capabilities.drop=["ALL"]')
    check(lambda c: sc(c).get("runAsNonRoot", psc.get("runAsNonRoot")) is not True, "runAsNonRoot != true",
          "must set securityContext.runAsNonRoot=true")
    check(lambda c: sc(c).get("runAsUser", psc.get("runAsUser")) == 0, "runAsUser=0", "must not set securityContext.runAsUser=0")
    check(lambda c: (sc(c).get("seccompProfile") or psc.get("seccompProfile") or {}).get("type") not in ("RuntimeDefault", "Localhost"),
          "seccompProfile", 'must set securityContext.seccompProfile.type to "RuntimeDefault" or "Localhost"')
    return out


def admit(state: dict, ns: str, pod: dict) -> str | None:
    namespace = M.get(state, "Namespace", "", ns)
    level = (((namespace or {}).get("metadata") or {}).get("labels") or {}).get(ENFORCE)
    found = violations(level, pod.get("spec") or {})
    if found:
        return f'pods "{M.name_of(pod)}" is forbidden: violates PodSecurity "{level}:latest": {", ".join(found)}'
    return None
