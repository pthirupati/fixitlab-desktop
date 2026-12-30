from django.apps import AppConfig


class ItsmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.itsm"
    verbose_name = "ITSM (ServiceNow-style ticketing)"

    def ready(self):
        from apps.labs.provisioner.simulation import event_bus

        from .operations import on_change

        event_bus.subscribe(on_change)
