from django.apps import AppConfig

class LabsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.labs"

    def ready(self):
        import apps.labs.signals  # noqa
        import apps.labs.crosstech_labs  # noqa: F401 - registers the cross-technology labs

