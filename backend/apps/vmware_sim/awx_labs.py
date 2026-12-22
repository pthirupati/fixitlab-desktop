"""Graded Ansible / AWX labs: registry. The labs live in family modules that register at import time:

    awx_labs_ctl   - controller-side faults: SCM project sync, inventory/limit, job-template prerequisites
    awx_labs_play  - playbook and run semantics: diagnosis, YAML/handlers, idempotency, vault, check mode, tags, survey

A lab is a planted fault in the controller state (projects, inventory, credentials, templates, the SCM fixture and the managed
nodes) plus a checklist of predicates over that state and over the job history. See `awx_ops.LIMITS` and `awx_runner.LIMITS`.
"""

from __future__ import annotations

from . import graded_labs

LABS = graded_labs.LabSet("awx", families=("awx_labs_ctl", "awx_labs_play", "awx_labs_play2", "awx_labs_play3", "awx_labs_ctl2"))
