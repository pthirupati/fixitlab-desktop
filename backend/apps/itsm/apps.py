import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class ItsmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.itsm"
    verbose_name = "ITSM (ServiceNow-style ticketing)"

    def ready(self):
        from apps.labs.provisioner.simulation import event_bus

        from .operations import on_change

        event_bus.subscribe(on_change)
        from django.db.models.signals import post_save

        post_save.connect(open_lab_incident, sender="labs.LabSession", dispatch_uid="itsm_lab_incident")


def open_lab_incident(sender, instance, **kwargs) -> None:
    """A scored lab starts with something broken: its incident is raised as soon as it runs, on the configuration
    item of the lab's server when that is a company one."""
    if instance.status != "RUNNING":
        return
    try:
        from django.db import transaction

        from apps.labs.provisioner.simulation.server_identity import get_primary

        from . import approvals, change
        from .models import ItsmTicket

        if not change.scope(instance.id)["controlled"]:
            return
        opened = None
        with transaction.atomic():
            if ItsmTicket.objects.filter(session_id=instance.id, parent__isnull=True).exists():
                return
            ticket = change.incident_for(instance.id)
            if ticket is None:
                return
            ci = approvals.find_ci((get_primary(str(instance.id)) or {}).get("hostname", ""))
            if (ticket.action_params or {}).get("ci") != (ci or {}).get("id"):
                ticket.action_params = {**(ticket.action_params or {}), "ci": ci["id"] if ci else ""}
                ticket.save(update_fields=["action_params", "updated_at"])
            opened = ticket
        if opened is not None:
            from . import product_labs

            product_labs.opened(opened)  # a product lab's incident is on its own configuration item, with an alert
    except Exception:  # noqa: BLE001 - the ticket follows the lab; it is not a condition of starting it
        logger.warning("no incident for lab session %s", instance.pk, exc_info=True)
