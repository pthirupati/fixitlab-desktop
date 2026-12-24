"""`check.sh` typed in the lab terminal: the same grading the Check Solution button runs, without completing the lab."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

NOT_SCORED = "check.sh: this practice lab is not scored. Compare the system state with the ticket."


def _grade(session_id: str) -> tuple[int, str]:
    from apps.labs.models import LabSession
    from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner

    session = LabSession.objects.select_related("scenario").filter(id=session_id).first()
    if session is None:
        return 127, "bash: check.sh: command not found"
    scenario = session.scenario
    if scenario.is_practice:
        return 0, NOT_SCORED
    passed, message = SimulationProvisioner().run_validation(
        session.container_id, scenario.validation_script, scenario.slug)
    return (0, f"PASS: {message}") if passed else (1, f"FAIL: {message}")


def _grade_in_thread(session_id: str) -> tuple[int, str]:
    from django.db import connection
    try:
        return _grade(session_id)
    finally:
        connection.close()


def run_check(session_id: str | None) -> tuple[int, str]:
    """(exit code, text to print)."""
    if not session_id:
        return 127, "bash: check.sh: command not found"
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _grade(session_id)
    with ThreadPoolExecutor(max_workers=1) as pool:      # the ORM refuses to run on an event loop thread
        return pool.submit(_grade_in_thread, session_id).result(timeout=60)
