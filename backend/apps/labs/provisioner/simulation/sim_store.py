"""Where simulator state lives: a durable database row per environment and engine, with the cache in front of it.

An environment is any id the engines are keyed on. It is durable when it has an owner: a lab session that is
provisioning or running, or an environment first saved with an explicit ``user``. Every other id (previews, unit
tests) stays in the cache only, which is how all state behaved before.

Engines own their state and register here: ``register(name, prefix=..., resources=..., drop=...)``. The resource
index is always derived from that state; nothing here keeps a second copy of it.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from functools import wraps
from importlib import import_module
from typing import Any, Callable

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, InterfaceError, connection, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

ACTIVE_LAB_STATUSES = ("PROVISIONING", "RUNNING")
# The engines that feed the resource index. Importing one registers it.
ENGINE_MODULES = (
    "apps.vmware_sim.engine",
    "apps.vmware_sim.k8s_engine",
    "apps.vmware_sim.docker_engine",
    "apps.vmware_sim.netapp_engine",
    "apps.vmware_sim.commvault_engine",
    "apps.vmware_sim.dellemc_engine",
    "apps.vmware_sim.aws_engine",
    "apps.vmware_sim.azure_engine",
    "apps.vmware_sim.gcp_engine",
    "apps.vmware_sim.dcgpu_engine",
    "apps.vmware_sim.aiml_engine",
    "apps.vmware_sim.awx_engine",
    "apps.vmware_sim.baremetal_engine",
    "apps.vmware_sim.cicd_engine",
    "apps.vmware_sim.datacenter_engine",
    "apps.vmware_sim.datascience_engine",
    "apps.vmware_sim.monitoring_engine",
    "apps.vmware_sim.netlab_engine",
    "apps.vmware_sim.nmap_engine",
    "apps.vmware_sim.openstack_engine",
    "apps.vmware_sim.peoplesoft_engine",
    "apps.vmware_sim.secops_engine",
    "apps.vmware_sim.soc_engine",
    "apps.vmware_sim.terraform_engine",
    "apps.vmware_sim.windows_engine",
    "apps.vmware_sim.gpu_engine",
    "apps.vmware_sim.mesh_engine",
    "apps.vmware_sim.otel_engine",
    "apps.vmware_sim.vyos_views",
    "apps.vmware_sim.wireshark_engine",
    "apps.labs.provisioner.simulation.server_identity",
    "apps.labs.provisioner.simulation.company_env",
    "apps.labs.provisioner.simulation.event_bus",
    "apps.itsm.assets",
    "apps.labs.provisioner.simulation.hw_faults",
    "apps.labs.provisioner.simulation.aws_bridge",
    "apps.labs.provisioner.simulation.azure_bridge",
    "apps.labs.provisioner.simulation.commvault_bridge",
    "apps.labs.provisioner.simulation.datacenter_bridge",
    "apps.labs.provisioner.simulation.dellemc_bridge",
    "apps.labs.provisioner.simulation.gcp_bridge",
    "apps.labs.provisioner.simulation.netapp_bridge",
    "apps.labs.provisioner.simulation.openstack_bridge",
    "apps.labs.provisioner.simulation.soc_bridge",
    "apps.labs.provisioner.simulation.vmware_bridge",
    "apps.labs.provisioner.simulation.chaos_engine",
)
MAX_EVENTS_PER_SAVE = 20
LOCK_WAIT_SECONDS = 10
LOCK_TTL_SECONDS = 30


@dataclass(frozen=True)
class EngineSpec:
    name: str
    prefix: str
    ttl: int
    schema_version: int = 1
    upgrade: Callable[[Any, int], Any] | None = None  # (data, stored_version) -> data at schema_version
    resources: Callable[[Any], list] | None = None
    drop: Callable[[str], None] | None = None

    def key(self, env_id) -> str:
        return f"{self.prefix}:{env_id}"

    def mark(self, env_id) -> str:
        """Cache key remembering what is already in the database, so an unchanged state is not written again."""
        return f"simdoc_saved:{self.name}:{env_id}"


_engines: dict[str, EngineSpec] = {}


def register(name: str, *, prefix: str, ttl: int = 7200, schema_version: int = 1, upgrade=None, resources=None,
             drop=None) -> None:
    _engines[name] = EngineSpec(name, prefix, ttl, schema_version, upgrade, resources, drop)


def _load_engines() -> None:
    for module in ENGINE_MODULES:
        import_module(module)


def _uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


# ── database access ──────────────────────────────────────────────────────

_NO_STORE = object()


def _db(operation):
    """Run a query. Returns ``_NO_STORE`` where there is no database to use (no table yet, or a test without
    database access). A real database failure is raised: treating it as "no saved state" would reset the learner's."""

    def guarded():
        if connection.in_atomic_block:  # a failed query must not poison the caller's transaction
            with transaction.atomic():
                return operation()
        return operation()

    def in_thread():
        try:
            return guarded()
        finally:
            connection.close()

    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return guarded()
        # Django refuses ORM calls on an event loop thread (terminal websockets).
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(in_thread).result()
    except (DatabaseError, InterfaceError) as exc:
        message = str(exc).lower()
        if "no such table" in message or ("relation" in message and "does not exist" in message):
            return _NO_STORE
        raise
    except Exception:
        logger.debug("simulator store: database not available", exc_info=True)
        return _NO_STORE


def _owner_id(env: uuid.UUID):
    from apps.labs.models import LabSession, SimDocument

    owner = LabSession.objects.filter(pk=env, status__in=ACTIVE_LAB_STATUSES).values_list("user_id", flat=True).first()
    if owner is None:
        owner = SimDocument.objects.filter(env_id=env).values_list("user_id", flat=True).first()
    return owner


def _persist(env: uuid.UUID, spec: EngineSpec, blob: str, user) -> bool:
    from apps.labs.models import SimDocument

    def write():
        found = SimDocument.objects.filter(env_id=env, engine=spec.name).values_list("pk", "schema_version").first()
        if found:
            if found[1] > spec.schema_version:  # written by a newer version of the app: keep it
                return False
            SimDocument.objects.filter(pk=found[0]).update(
                data=blob, schema_version=spec.schema_version, updated_at=timezone.now(),
            )
            return True
        owner = user.pk if user is not None else _owner_id(env)
        if owner is None:
            return False
        SimDocument.objects.update_or_create(
            env_id=env, engine=spec.name,
            defaults={"user_id": owner, "data": blob, "schema_version": spec.schema_version},
        )
        return True

    try:
        return _db(write) is True
    except (DatabaseError, InterfaceError):
        # The cache has the new state and the next save tries again; do not fail the learner's action.
        logger.warning("simulator store: could not save %s for %s", spec.name, env, exc_info=True)
        return False


# ── load / save / delete ─────────────────────────────────────────────────

def load(env_id, engine: str):
    """The engine's state for this environment, or None. Never creates one."""
    spec = _engines[engine]
    raw = cache.get(spec.key(env_id))
    if raw is not None:
        return json.loads(raw) if isinstance(raw, str) else raw
    env = _uuid(env_id)
    if env is None:
        return None

    def read():
        from apps.labs.models import SimDocument

        return SimDocument.objects.filter(env_id=env, engine=engine).values_list("data", "schema_version").first()

    row = _db(read)
    if row is _NO_STORE or row is None:
        return None
    blob, version = row
    if version > spec.schema_version:
        return None
    try:
        data = json.loads(blob)
    except ValueError:
        # A damaged row can never be read again: keeping it would fail this environment on every request.
        logger.warning("simulator store: saved %s state for %s is unreadable; starting it again", engine, env_id)
        return None
    if version < spec.schema_version and spec.upgrade:
        data = spec.upgrade(data, version)
        blob = json.dumps(data, default=str)
    cache.set(spec.key(env_id), blob, spec.ttl)
    return data


def load_or_remember(env_id, engine: str, default):
    """``load``, keeping ``default`` in the cache when nothing is saved, so asking again costs no query."""
    found = load(env_id, engine)
    if found is None:
        spec = _engines[engine]
        cache.add(spec.key(env_id), json.dumps(default), spec.ttl)
        return default
    return found


def save(env_id, engine: str, data, *, user=None) -> None:
    spec = _engines[engine]
    key = spec.key(env_id)
    blob = json.dumps(data, default=str)
    before = cache.get(key) if spec.resources else None
    cache.set(key, blob, spec.ttl)
    if isinstance(before, str) and before != blob:
        _publish_changes(str(env_id), spec, before, blob)
    env = _uuid(env_id)
    if env is None:
        return
    digest = hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()
    if user is None and cache.get(spec.mark(env_id)) == digest:
        return
    if _persist(env, spec, blob, user):
        cache.set(spec.mark(env_id), digest, spec.ttl)


def delete(env_id, engine: str) -> None:
    spec = _engines[engine]
    if spec.resources:
        from . import company_env

        if engine in company_env.POWER_ENGINES:
            company_env.forget_engine(env_id, engine)
    cache.delete(spec.key(env_id))
    cache.delete(spec.mark(env_id))
    env = _uuid(env_id)
    if env is None:
        return

    def remove():
        from apps.labs.models import SimDocument

        SimDocument.objects.filter(env_id=env, engine=engine).delete()

    _db(remove)


def forget(env_id) -> None:
    """Delete the durable rows of an environment and leave the cached copies to expire."""
    env = _uuid(env_id)
    if env is None:
        return
    for spec in list(_engines.values()):
        cache.delete(spec.mark(env_id))

    def remove():
        from apps.labs.models import SimDocument

        SimDocument.objects.filter(env_id=env).delete()

    _db(remove)


def drop_environment(env_id) -> None:
    """Remove everything the registered engines hold for this environment, cached and durable."""
    _load_engines()
    for spec in list(_engines.values()):
        try:
            if spec.drop:
                spec.drop(str(env_id))
            else:
                delete(env_id, spec.name)
        except Exception:
            logger.warning("simulator store: could not drop %s for %s", spec.name, env_id, exc_info=True)
    forget(env_id)


# ── resource index and events ────────────────────────────────────────────

def resource(engine: str, kind: str, name: str, status: str, *, depends_on=(), attrs=None, scope: str = "") -> dict:
    """One row of the index. ``status`` is up, down, degraded, pending or maintenance."""
    ident = f"{scope}/{name}" if scope else name
    return {"id": f"{engine}:{kind}:{ident}", "kind": kind, "name": name, "engine": engine, "status": status,
            "depends_on": list(depends_on), "attrs": attrs or {}}


def _derive(spec: EngineSpec, data) -> list[dict]:
    try:
        return spec.resources(data)
    except Exception:
        logger.debug("simulator store: no resource list for %s", spec.name, exc_info=True)
        return []


def resources(env_id) -> list[dict]:
    """Every resource of every engine that has state in this environment."""
    _load_engines()
    indexed = [spec for spec in _engines.values() if spec.resources]
    stored = _stored_engines(env_id)
    out: list[dict] = []
    for spec in indexed:
        if spec.name not in stored and cache.get(spec.key(env_id)) is None:
            continue
        data = load(env_id, spec.name)  # a fresh copy, so the adapter may change it
        if data is not None:
            out.extend(_derive(spec, data))
    return out


def _stored_engines(env_id) -> set[str]:
    """Which engines have a durable row for this environment: one query instead of one per engine."""
    env = _uuid(env_id)
    if env is None:
        return set()

    def read():
        from apps.labs.models import SimDocument

        return set(SimDocument.objects.filter(env_id=env).values_list("engine", flat=True))

    found = _db(read)
    return set() if found is _NO_STORE else found


def _publish_changes(env_id: str, spec: EngineSpec, before: str, after: str) -> None:
    """Put resources that appeared, disappeared or changed status on the environment's event feed."""
    try:
        old = {r["id"]: r for r in _derive(spec, json.loads(before))}
        new = {r["id"]: r for r in _derive(spec, json.loads(after))}
        changes = [("resource.status", r, old[i]["status"]) for i, r in new.items()
                   if i in old and old[i]["status"] != r["status"]]
        changes += [("resource.added", r, "") for i, r in new.items() if i not in old]
        changes += [("resource.removed", r, r["status"]) for i, r in old.items() if i not in new]
        from . import event_bus
        from .company_env import note_changes

        moved = note_changes(env_id, spec.name, old, new)  # also sees a reboot or a resize, which change no status
        moved = event_bus.note_changes(env_id, spec.name, old, new) or moved
        if not changes:
            if moved:
                event_bus.dispatch(env_id)
            return
        from .server_identity import new_trace_id, publish_event

        trace_id = new_trace_id()  # one change to the engine, one trace
        for kind, row, previous in changes[:MAX_EVENTS_PER_SAVE]:
            publish_event(env_id, kind, {
                "engine": spec.name, "resource_id": row["id"], "kind": row["kind"], "name": row["name"],
                "status": "" if kind == "resource.removed" else row["status"], "previous": previous,
            }, trace_id=trace_id)
        if moved:
            event_bus.dispatch(env_id)
    except Exception:
        logger.debug("simulator store: could not publish changes for %s", env_id, exc_info=True)


# ── per-environment lock ─────────────────────────────────────────────────

_guard = threading.Lock()
_thread_locks: dict[str, threading.RLock] = {}
_held = threading.local()


@contextmanager
def lock(env_id):
    """One writer per environment at a time. Reentrant within a thread. A server with several workers also takes a
    cache lock. If a lock cannot be had in time the caller carries on, as it did before there was one."""
    env = str(env_id)
    held = _held.__dict__.setdefault("envs", set())
    if env in held:
        yield
        return
    with _guard:
        local = _thread_locks.setdefault(env, threading.RLock())
    got_local = local.acquire(timeout=LOCK_WAIT_SECONDS)
    token = None
    try:
        if not getattr(settings, "DESKTOP_MODE", False):  # the desktop engine is a single process
            token = _take_cache_lock(env)
        held.add(env)
        try:
            yield
        finally:
            held.discard(env)
    finally:
        if token and cache.get(f"sim_lock:{env}") == token:
            cache.delete(f"sim_lock:{env}")
        if got_local:
            local.release()


def _take_cache_lock(env: str) -> str | None:
    key, token = f"sim_lock:{env}", uuid.uuid4().hex
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    unreadable = 0
    while time.monotonic() < deadline:
        if cache.add(key, token, LOCK_TTL_SECONDS):
            return token
        # Refused with nothing there means the cache is down, not that someone holds the lock.
        unreadable = unreadable + 1 if cache.get(key) is None else 0
        if unreadable >= 3:
            break
        time.sleep(0.02)
    logger.warning("simulator store: continuing without the lock for %s", env)
    return None


def locked(function):
    """Hold the environment's lock while ``function(session_id, ...)`` runs."""

    @wraps(function)
    def wrapper(session_id, *args, **kwargs):
        with lock(session_id):
            return function(session_id, *args, **kwargs)

    return wrapper
