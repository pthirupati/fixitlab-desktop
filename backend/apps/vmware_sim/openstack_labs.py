"""Registry of graded OpenStack labs (slug prefix `os-`, plus the two hand-made `openstack-*` labs rebuilt).

Same contract as `graded_labs.LabSet`: a lab is a planted fault in the world model of `openstack_world` and a task list
whose predicates read that state. See `openstack_labs_core` for the labs themselves.
"""

from __future__ import annotations

from . import graded_labs

LABS = graded_labs.LabSet("openstack", families=("openstack_labs_core", "openstack_labs_more", "openstack_labs_practice"))
register = LABS.register


def setup_lab(state: dict, slug: str) -> bool:
    if not LABS.has_lab(slug):
        return False
    LABS.setup_lab(state, slug)
    return True


def lab_block(state: dict, slug: str) -> dict | None:
    return LABS.lab_block(state, slug)


def task_results(state: dict, slug: str) -> list[dict] | None:
    return LABS.task_results(state, slug)


def validate_lab(state: dict, slug: str) -> tuple[bool, str] | None:
    return LABS.validate(state, slug)
