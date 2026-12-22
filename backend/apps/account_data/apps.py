from django.apps import AppConfig


class AccountDataConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.account_data"

    def ready(self):
        from . import signals  # noqa: F401  (connects the completion recorder)
