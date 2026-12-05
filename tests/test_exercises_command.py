"""Commande `load_exercises` : chargement du catalogue hors interface."""

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from exercises.models import Exercise

pytestmark = pytest.mark.django_db

TOTAL = 4


def executer(*args) -> str:
    sortie = StringIO()
    call_command("load_exercises", *args, stdout=sortie)
    return sortie.getvalue()


def test_sync_exercise_images_recopie_les_illustrations_absentes(settings, tmp_path):
    """Lancée par le conteneur à chaque démarrage (issue #182)."""
    source = tmp_path / "source_images" / "Barbell_Squat"
    source.mkdir(parents=True)
    (source / "0.jpg").write_bytes(b"face")
    settings.EXERCISES_IMAGES_SOURCE = str(tmp_path / "source_images")
    settings.MEDIA_ROOT = str(tmp_path / "media")
    sortie = StringIO()

    call_command("sync_exercise_images", stdout=sortie)

    assert (tmp_path / "media" / "exercises" / "Barbell_Squat" / "0.jpg").exists()
    assert "Illustrations copiées : 1." in sortie.getvalue()


def test_sync_exercise_images_sans_rien_a_copier(settings, tmp_path):
    settings.EXERCISES_IMAGES_SOURCE = str(tmp_path / "introuvable")
    settings.MEDIA_ROOT = str(tmp_path / "media")
    sortie = StringIO()

    call_command("sync_exercise_images", stdout=sortie)

    assert "Rien à faire" in sortie.getvalue()


@pytest.mark.empty_catalog
def test_la_commande_charge_le_catalogue():
    sortie = executer()

    assert Exercise.objects.count() == TOTAL
    assert f"{TOTAL} exercices chargés" in sortie


def test_la_commande_ne_recharge_pas_un_catalogue_complet():
    """Elle tourne à chaque déploiement : elle doit être sans effet quand tout est là."""
    sortie = executer()

    assert "Rien à faire" in sortie


def test_l_option_force_reimporte_malgre_tout():
    Exercise.objects.filter(slug="Barbell_Squat").update(name="Nom obsolète")

    executer("--force")

    assert Exercise.objects.get(slug="Barbell_Squat").name == "Barbell Squat"


@pytest.mark.empty_catalog
def test_une_source_absente_fait_echouer_la_commande(settings, tmp_path):
    """Un déploiement doit s'arrêter net plutôt que démarrer sans catalogue."""
    settings.EXERCISES_SOURCE = str(tmp_path / "introuvable.json")

    with pytest.raises(CommandError, match="introuvable"):
        executer("--force")


@pytest.mark.empty_catalog
def test_une_source_vide_ne_fait_pas_echouer_la_commande(settings, tmp_path):
    """Rien à charger n'est pas une erreur — et surtout pas un amorçage sans fin."""
    source = tmp_path / "vide.json"
    source.write_text(json.dumps([]), encoding="utf-8")
    settings.EXERCISES_SOURCE = str(source)

    executer()

    assert Exercise.objects.count() == 0


def test_loption_traduire_sans_fournisseur_previent_et_continue():
    sortie = executer("--traduire")

    assert "Aucun fournisseur IA actif" in sortie
    assert f"{TOTAL} exercices chargés" in sortie
    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == []


def test_loption_traduire_appelle_la_traduction(monkeypatch):
    from exercises import catalog

    monkeypatch.setattr(
        catalog.translation, "translate_instructions", lambda instructions: ["Traduit."]
    )
    # Simule un fournisseur actif pour passer l'avertissement d'absence — la
    # commande importe `get_active_client` localement à chaque appel.
    monkeypatch.setattr("aiproviders.clients.get_active_client", lambda: object())

    executer("--traduire")

    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == ["Traduit."]


@pytest.mark.empty_catalog
def test_une_source_vide_n_immobilise_pas_l_ecran_de_chargement(settings, tmp_path, logged_client):
    from django.urls import reverse

    source = tmp_path / "vide.json"
    source.write_text(json.dumps([]), encoding="utf-8")
    settings.EXERCISES_SOURCE = str(source)

    response = logged_client.get(reverse("exercises:loading"))

    assert response.status_code == 302
    assert response.url == reverse("core:home")
