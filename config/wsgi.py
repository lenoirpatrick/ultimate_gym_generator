"""Point d'entrée WSGI (Gunicorn)."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.base")

application = get_wsgi_application()

# Gunicorn ne lance pas les contrôles système : sans ce garde-fou, une feuille
# de style absente, périmée ou non publiée passerait inaperçue (issue #171).
from core.checks import guard_startup  # noqa: E402

guard_startup()
