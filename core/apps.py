from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Socle"

    def ready(self) -> None:
        # Enregistre le contrôle système de la feuille de style (issue #171).
        from . import checks  # noqa: F401
