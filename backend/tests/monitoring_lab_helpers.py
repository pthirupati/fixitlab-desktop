"""Shared driver for the monitoring lab tests: one learner session against the real engine (locmem cache)."""

import json
import uuid

from apps.vmware_sim import monitoring_engine as m

PROM = "/etc/prometheus/prometheus.yml"
ALERTS = "/etc/prometheus/rules/alerts.yml"
RECORD = "/etc/prometheus/rules/recording.yml"
AM = "/etc/alertmanager/alertmanager.yml"

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "monitoring-labs"}}


class Lab:
    def __init__(self, slug):
        self.slug = slug
        self.sid = str(uuid.uuid4())
        m.get_state(self.sid, slug)

    # -- raw access ---------------------------------------------------------
    def mon(self):
        return m._load_session(self.sid)["state"]["mon"]

    def act(self, action, payload=None, ok=True):
        res = m.apply_action(self.sid, action, payload or {})
        if ok:
            assert res.get("ok"), f"{action} failed: {res}"
        return res

    def state(self):
        return m.get_state(self.sid, self.slug)

    def mon_view(self):
        return m.get_state(self.sid, self.slug)["mon_view"]

    # -- file edits ---------------------------------------------------------
    def text(self, path):
        return self.mon()["files"][path]

    def edit(self, path, old, new):
        text = self.text(path)
        assert old in text, f"{old!r} not found in {path}"
        self.act("mon_file_save", {"path": path, "text": text.replace(old, new, 1)})

    def write(self, path, text):
        self.act("mon_file_save", {"path": path, "text": text})

    def reload(self):
        res = self.act("mon_prom_reload")
        return res

    def reload_am(self):
        return self.act("mon_am_reload")

    def wait(self, minutes):
        return self.act("mon_advance", {"minutes": minutes})

    # -- grafana ------------------------------------------------------------
    def graf(self, kind, key=None):
        g = self.mon()["grafana"]
        coll = {"datasource": "datasources", "dashboard": "dashboards", "alert_rule": "alert_rules", "contact_point": "contact_points",
                "mute_timing": "mute_timings", "library_panel": "library_panels", "folder": "folders", "team": "teams"}.get(kind)
        if kind == "policy":
            return json.loads(json.dumps(g["policy"]))
        idk = {"contact_point": "name", "mute_timing": "name", "folder": "title", "team": "name"}.get(kind, "uid")
        return json.loads(json.dumps(next(x for x in g[coll] if x[idk] == key)))

    def save(self, kind, obj, original=None, ok=True):
        payload = {"kind": kind, "json": json.dumps(obj)}
        if original:
            payload["original"] = original
        return self.act("mon_graf_save", payload, ok=ok)

    # -- grading --------------------------------------------------------------
    def tasks(self):
        return {t["id"]: t["done"] for t in m.lab_task_results(self.sid, self.slug)}

    def detail(self, tid):
        return next(t["detail"] for t in m.lab_task_results(self.sid, self.slug) if t["id"] == tid)

    def verdict(self):
        return m.validate_monitoring_lab(self.sid, self.slug)

    def drop(self):
        m.drop_session(self.sid)
