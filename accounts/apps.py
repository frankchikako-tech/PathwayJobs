from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        # Registers the RESEND_API_KEY/SITE_URL production checks —
        # see accounts/checks.py for why these exist.
        from . import checks  # noqa: F401
