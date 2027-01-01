"""The incident a hardware fault opens, on the configuration item of the machine it is on.

Resolving it goes through ``company_incidents``: it is refused while the machine is still degraded, so it closes only
after the real repair.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def open_for(session_id, host: str, fault: dict) -> str:
    """The number of the open incident for this machine, raising one if needed. "" when the lab has no user or the
    machine has no configuration item; a failure here never blocks the fault itself."""
    try:
        from apps.labs.models import LabSession

        from . import company, company_incidents
        from . import constants as C
        from .models import ItsmTicket

        session = LabSession.objects.filter(pk=session_id).select_related("user").first()
        if session is None:
            return ""
        item = next((i for i in company.snapshot(session.user)["items"]
                     if str(i["name"]).split(".")[0].lower() == host), None)
        if item is None:
            return ""
        open_one = ItsmTicket.objects.filter(
            user=session.user, scenario__isnull=True, state__in=list(C.ACTIVE_STATES), action_params__ci=item["id"],
        ).first()
        if open_one:
            return open_one.number
        return company_incidents.raise_incident(session.user, item["id"]).number
    except Exception:  # noqa: BLE001 - the ticket is a consequence of the fault, not a condition of it
        logger.warning("no incident for hardware fault %s on %s", fault.get("id"), host, exc_info=True)
        return ""
