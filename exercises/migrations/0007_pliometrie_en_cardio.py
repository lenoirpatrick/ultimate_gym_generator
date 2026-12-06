"""Reclasse en cardio les pliométriques de type circuit (issue #200)."""

from django.db import migrations

# Copie figée de `exercises.catalog.CARDIO_OVERRIDES` à la date de la
# migration : une migration ne doit pas dépendre du code applicatif courant.
SLUGS = (
    "Carioca_Quick_Step",
    "Double_Leg_Butt_Kick",
    "Fast_Skipping",
    "Knee_Tuck_Jump",
    "Lateral_Bound",
    "Mountain_Climbers",
    "Scissors_Jump",
    "Star_Jump",
)


def classer_en_cardio(apps, schema_editor):
    """Reclasse les fiches déjà chargées sans attendre un rechargement du catalogue."""
    apps.get_model("exercises", "Exercise").objects.filter(slug__in=SLUGS).update(
        category="cardio"
    )


def rendre_a_la_pliometrie(apps, schema_editor):
    apps.get_model("exercises", "Exercise").objects.filter(slug__in=SLUGS).update(
        category="plyometrics"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("exercises", "0006_exercice_source_licence"),
    ]

    operations = [
        migrations.RunPython(classer_en_cardio, rendre_a_la_pliometrie),
    ]
