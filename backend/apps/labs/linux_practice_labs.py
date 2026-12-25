"""Graded linux / rhel-linux / shell-script practice tickets (registered into linux_labs by the hook at the end of that module)."""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_labs as L

from . import linux_practice_faults_a, linux_practice_faults_b, linux_practice_faults_c, linux_practice_faults_d  # noqa: F401
from .linux_practice_core import assemble
from .linux_practice_scripts import PRACTICE as SCRIPTS
from .linux_practice_table import TABLE

PRACTICE = {}
for _slug, (_tech, _difficulty, _title, _specs) in TABLE.items():
    PRACTICE[_slug] = L.register(assemble(_slug, _tech, _difficulty, _title, _specs)) or L.LABS[_slug]
PRACTICE.update(SCRIPTS)
