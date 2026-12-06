"""Source et licence des fiches d'exercice (issue #194)."""

import json

import pytest
from django.template.loader import render_to_string
from django.urls import reverse

from exercises import catalog
from exercises.models import UNLICENSE, UNLICENSE_URL, Exercise

pytestmark = pytest.mark.django_db

WGER = {
    "source": "wger",
    "license": "CC-BY-SA 4",
    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "license_author": "Alex Exemple",
    "source_url": "https://wger.de/fr/exercise/1234/view-base",
}


def _source(settings, tmp_path, filename: str = "source.json", **provenance) -> None:
    # Un fichier par version : le catalogue met sa lecture en cache par chemin et
    # date de modification, qu'une réécriture dans la même milliseconde ne change pas.
    path = tmp_path / filename
    entry = {
        "id": "Jumping_Jacks",
        "name": "Jumping Jacks",
        "category": "cardio",
        "level": "beginner",
        "instructions": ["Sauter en écartant bras et jambes."],
        **provenance,
    }
    path.write_text(json.dumps([entry]), encoding="utf-8")
    settings.EXERCISES_SOURCE = str(path)


def _credit(exercise: Exercise) -> str:
    return render_to_string("exercises/partials/description.html", {"exercise": exercise})


# --------------------------------------------------------------------------- #
# Modèle et import
# --------------------------------------------------------------------------- #


def test_une_fiche_du_catalogue_d_origine_est_sous_unlicense():
    squat = Exercise.objects.get(slug="Barbell_Squat")

    assert squat.source == Exercise.Source.FREE_EXERCISE_DB
    assert squat.license == UNLICENSE
    assert squat.license_url == UNLICENSE_URL
    assert squat.license_author == ""
    assert squat.source_url == ""
    assert not squat.requires_attribution


def test_une_fiche_creee_sans_provenance_prend_celle_du_catalogue_d_origine():
    fiche = Exercise.objects.create(slug="nouvelle", name="Nouvelle", category="strength")

    assert fiche.source == Exercise.Source.FREE_EXERCISE_DB
    assert fiche.license == UNLICENSE


def test_l_import_enregistre_source_et_licence(settings, tmp_path):
    _source(settings, tmp_path, **WGER)

    catalog.import_all()

    fiche = Exercise.objects.get(slug="Jumping_Jacks")
    assert fiche.source == Exercise.Source.WGER
    assert fiche.license == "CC-BY-SA 4"
    assert fiche.license_url == WGER["license_url"]
    assert fiche.license_author == "Alex Exemple"
    assert fiche.source_url == WGER["source_url"]
    assert fiche.requires_attribution


def test_une_entree_sans_provenance_est_sous_unlicense(settings, tmp_path):
    _source(settings, tmp_path)

    catalog.import_all()

    fiche = Exercise.objects.get(slug="Jumping_Jacks")
    assert fiche.source == Exercise.Source.FREE_EXERCISE_DB
    assert fiche.license == UNLICENSE
    assert fiche.license_url == UNLICENSE_URL


def test_une_licence_sans_adresse_n_herite_pas_de_celle_de_l_unlicense(settings, tmp_path):
    _source(settings, tmp_path, source="wger", license="CC-BY-SA 3")

    catalog.import_all()

    assert Exercise.objects.get(slug="Jumping_Jacks").license_url == ""


def test_une_source_inconnue_retombe_sur_le_catalogue_d_origine(settings, tmp_path):
    _source(settings, tmp_path, source="ailleurs")

    catalog.import_all()

    assert Exercise.objects.get(slug="Jumping_Jacks").source == Exercise.Source.FREE_EXERCISE_DB


def test_un_reimport_met_a_jour_la_licence(settings, tmp_path):
    _source(settings, tmp_path, **WGER)
    catalog.import_all()
    _source(
        settings, tmp_path, "source-2.json", **{**WGER, "license": "CC0", "license_author": "Autre"}
    )

    catalog.import_all()

    fiche = Exercise.objects.get(slug="Jumping_Jacks")
    assert fiche.license == "CC0"
    assert fiche.license_author == "Autre"


@pytest.mark.parametrize(
    ("license", "attendu"),
    [(UNLICENSE, False), ("CC0", False), ("CC-BY 4", True), ("CC-BY-SA 3", True), ("ODbL", True)],
)
def test_seules_les_licences_hors_domaine_public_exigent_une_mention(license, attendu):
    assert Exercise(license=license).requires_attribution is attendu


# --------------------------------------------------------------------------- #
# Affichage
# --------------------------------------------------------------------------- #


def test_une_fiche_sous_licence_affiche_sa_mention(settings, tmp_path):
    _source(settings, tmp_path, **WGER)
    catalog.import_all()

    html = _credit(Exercise.objects.get(slug="Jumping_Jacks"))

    assert "ugg-exercise__credit" in html
    assert f'href="{WGER["source_url"]}"' in html
    assert ">wger.de</a>" in html
    assert "Alex Exemple" in html
    assert f'href="{WGER["license_url"]}" rel="noopener license"' in html
    assert ">CC-BY-SA 4</a>" in html


def test_une_mention_sans_adresses_reste_en_texte(settings, tmp_path):
    _source(settings, tmp_path, source="wger", license="CC-BY-SA 3")
    catalog.import_all()

    html = _credit(Exercise.objects.get(slug="Jumping_Jacks"))

    assert "ugg-exercise__credit" in html
    assert "wger.de" in html
    assert "CC-BY-SA 3" in html
    assert "<a href" not in html.split("ugg-exercise__credit")[1]


def test_une_fiche_du_domaine_public_n_affiche_aucune_mention():
    html = _credit(Exercise.objects.get(slug="Barbell_Squat"))

    assert "ugg-exercise__credit" not in html


def test_le_catalogue_affiche_la_mention(logged_client, settings, tmp_path):
    _source(settings, tmp_path, **WGER)
    catalog.import_all()

    content = logged_client.get(reverse("exercises:list")).content.decode()

    assert "Alex Exemple" in content
    assert ">CC-BY-SA 4</a>" in content
