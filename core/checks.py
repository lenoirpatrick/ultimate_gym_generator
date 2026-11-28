"""Contrôles de démarrage : feuille de style compilée et publiée (issue #171).

Deux points d'entrée, parce que Gunicorn ne lance pas les contrôles système :

- `stylesheet_check`, contrôle système Django — `runserver`, `migrate`,
  `collectstatic`, `check`… Bloquant hors `DEBUG` ; simple avertissement en
  développement, où `make css-watch` recompile au fil des modifications ;
- `guard_startup`, appelé par `config.wsgi` : refuse de servir l'application
  avec une feuille absente, périmée ou non publiée.

`STYLESHEET_CHECK` (`DJANGO_STYLESHEET_CHECK`) coupe les deux — tests et CI,
qui ne compilent pas le CSS, ou dépannage en production.
"""

from pathlib import Path

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register
from django.core.exceptions import ImproperlyConfigured

from . import stylesheet

ESCAPE_HATCH = "Pour passer outre en dépannage : DJANGO_STYLESHEET_CHECK=False."


@register(Tags.staticfiles)
def stylesheet_check(app_configs=None, **kwargs) -> list:
    if not settings.STYLESHEET_CHECK:
        return []
    level, check_id = (Warning, "core.W001") if settings.DEBUG else (Error, "core.E001")
    return [
        level(problem, hint=ESCAPE_HATCH, id=check_id)
        for problem in stylesheet.build_problems(Path(settings.BASE_DIR))
    ]


def guard_startup() -> None:
    """Lève `ImproperlyConfigured` si la feuille servie ne correspond pas aux sources."""
    if not settings.STYLESHEET_CHECK or settings.DEBUG:
        return
    base_dir = Path(settings.BASE_DIR)
    problems = stylesheet.build_problems(base_dir) + stylesheet.publish_problems(
        base_dir, Path(settings.STATIC_ROOT)
    )
    if problems:
        raise ImproperlyConfigured(
            "Démarrage refusé, feuille de style à jour requise. "
            + " ".join(problems)
            + " "
            + ESCAPE_HATCH
        )
