"""Recopie des illustrations du catalogue absentes du stockage média (issue #182).

Lancée par le point d'entrée du conteneur à chaque démarrage : une base reprise
d'une autre installation, ou un volume média neuf, retrouve ses illustrations
sans réimporter le catalogue.
"""

from typing import Any

from django.core.management.base import BaseCommand

from exercises import catalog


class Command(BaseCommand):
    help = "Copie vers le stockage média les illustrations d'exercices absentes."

    def handle(self, *args: Any, **options: Any) -> None:
        copied = catalog.sync_all_images()
        if copied:
            self.stdout.write(self.style.SUCCESS(f"Illustrations copiées : {copied}."))
        else:
            self.stdout.write("Illustrations à jour. Rien à faire.")
