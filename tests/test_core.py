"""Socle : sonde de santé, navigation principale et référentiel visuel."""

import re

import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_healthz_repond_200_quand_la_base_est_joignable(client):
    response = client.get(reverse("core:healthz"))

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "ok"}


@pytest.mark.django_db
def test_healthz_repond_503_quand_la_base_est_injoignable(client, monkeypatch):
    from django.db import connection

    def boom():
        raise RuntimeError("connexion perdue")

    monkeypatch.setattr(connection, "cursor", boom)

    response = client.get(reverse("core:healthz"))

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"


@pytest.mark.django_db
def test_healthz_echappe_a_la_redirection_https():
    """Issue #174 : la sonde du conteneur parle HTTP en local, derrière le proxy."""
    from django.test import Client, override_settings

    with override_settings(SECURE_SSL_REDIRECT=True):
        client = Client()
        assert client.get(reverse("core:healthz")).status_code == 200
        assert client.get(reverse("core:home")).status_code == 301


def test_localhost_reste_autorise_quelles_que_soient_les_adresses_configurees():
    """Issue #174 : la sonde du conteneur envoie `Host: localhost`."""
    import os
    import subprocess
    import sys

    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.base",
        "DJANGO_SECRET_KEY": "essai",
        "DJANGO_ALLOWED_HOSTS": "ugg.example.test",
    }
    code = "from django.conf import settings; print(','.join(settings.ALLOWED_HOSTS))"
    sortie = subprocess.run(  # noqa: S603 — commande entièrement constante
        [sys.executable, "-c", f"import django; django.setup(); {code}"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    ).stdout.strip()

    assert sortie == "ugg.example.test,localhost"


@pytest.mark.django_db
def test_accueil_est_public(client):
    assert client.get(reverse("core:home")).status_code == 200


def test_un_utilisateur_connecte_est_envoye_vers_ses_seances(logged_client):
    """Issue #105 : plus rien à configurer en arrivant, direction les séances."""
    response = logged_client.get(reverse("core:home"))

    assert response.status_code == 302
    assert response.url == reverse("workouts:list")


@pytest.mark.django_db
def test_le_pied_de_page_credite_le_referentiel_d_exercices(client):
    """Issue #33 : le catalogue et ses illustrations viennent de free-exercise-db."""
    content = client.get(reverse("core:home")).content.decode()

    assert "https://github.com/yuhonas/free-exercise-db" in content
    assert "Unlicense" in content


@pytest.mark.django_db
def test_le_pied_de_page_affiche_la_version_de_l_application(client):
    """Issue #100 : pyproject.toml reste l'unique source de vérité du numéro."""
    import tomllib

    with open("pyproject.toml", "rb") as fh:
        expected = tomllib.load(fh)["project"]["version"]

    content = client.get(reverse("core:home")).content.decode()

    assert f"Version {expected}" in content


# --------------------------------------------------------------------------- #
# Socle mobile (issue #24)
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_le_gabarit_couvre_l_encoche_et_colore_la_barre_du_navigateur(client):
    """Sans `viewport-fit=cover`, les marges --ugg-safe-* n'ont aucun effet."""
    content = client.get(reverse("core:home")).content.decode()

    assert "viewport-fit=cover" in content
    assert content.count('name="theme-color"') == 2


# --------------------------------------------------------------------------- #
# Navigation principale (issues #23, #76)
# --------------------------------------------------------------------------- #


def entetes_de_menu(content: str) -> list[str]:
    """Intitulés des groupes/sous-groupes rendus sur la page, dans l'ordre."""
    return re.findall(r'<p class="ugg-nav__heading">\s*([^<]+?)\s*</p>', content)


def test_les_deux_groupes_sont_toujours_presents(logged_client):
    """UGG et Compte sont visibles quel que soit le compte — seul le
    sous-groupe Configuration, sous Compte, dépend du personnel."""
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert entetes_de_menu(content) == ["UGG", "Compte"]
    assert reverse("workouts:list") in content
    assert reverse("accounts:profile") in content


def test_un_utilisateur_ordinaire_ne_voit_aucun_sous_groupe_configuration(logged_client):
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "Configuration" not in entetes_de_menu(content)
    assert reverse("accounts:user_list") not in content


def test_le_sous_groupe_configuration_n_apparait_que_pour_le_personnel(staff_client):
    content = staff_client.get(reverse("workouts:list")).content.decode()

    # Rendu deux fois (menu déroulant de la barre + tiroir), comme le reste
    # du menu — voir core/nav.py.
    assert entetes_de_menu(content).count("Configuration") == 2
    assert reverse("aiproviders:list") in content
    assert reverse("accounts:user_list") in content
    assert reverse("exercises:reload") in content


def test_le_compte_personnel_est_un_lien_direct_du_groupe_compte(logged_client):
    """Mon compte est un lien du groupe Compte, pas sous Configuration."""
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert content.count(reverse("accounts:profile")) == 2


def test_un_sous_groupe_vide_n_est_pas_titre(logged_client):
    """Un intitulé « Configuration » sans rien dessous ferait croire à un droit manquant."""
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "Configuration" not in entetes_de_menu(content)


def test_les_entrees_sont_rendues_en_barre_et_dans_le_tiroir(logged_client):
    """Une seule description, deux rendus : voir core/nav.py.

    Correspondance exacte de `href` plutôt qu'une simple sous-chaîne : cette
    page-ci EST les séances, dont les cartes listent chacune un lien vers
    « /seances/<id>/ » — une simple sous-chaîne « /seances/ » les compterait
    à tort avec les deux liens de nav (barre + tiroir).
    """
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert content.count(f'href="{reverse("workouts:list")}"') == 2
    assert "ugg-nav--dropdown" in content
    assert "ugg-nav--drawer" in content


def test_les_menus_de_la_barre_sont_mutuellement_exclusifs(logged_client):
    """Issue #103 : ouvrir un menu de la barre doit refermer les autres.

    `name` (natif, sans JavaScript) sur les `<details>` de la barre
    uniquement — jamais sur le tiroir mobile, seul de son espèce.
    """
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert content.count('class="ugg-nav ugg-nav--dropdown" name="ugg-nav-group"') == 2
    assert 'ugg-nav--drawer" name=' not in content


def test_le_module_apple_sante_a_disparu(logged_client):
    """Issue #168 : ni groupe de menu, ni route `/sante/`."""
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "Apple Santé" not in content
    assert logged_client.get("/sante/").status_code == 404


def test_l_ecran_courant_est_marque(logged_client):
    content = logged_client.get(reverse("exercises:list")).content.decode()

    assert content.count('aria-current="page"') == 2


@pytest.mark.django_db
def test_le_menu_ne_s_affiche_pas_sans_authentification(client):
    content = client.get(reverse("core:home")).content.decode()

    assert "ugg-nav__panel" not in content
    assert reverse("accounts:login") in content


@pytest.mark.django_db
def test_style_guide_est_masque_hors_debug(client, settings):
    settings.DEBUG = False
    assert client.get(reverse("core:style_guide")).status_code == 404


@pytest.mark.django_db
def test_style_guide_expose_les_trois_spinners_en_debug(client, settings):
    settings.DEBUG = True

    content = client.get(reverse("core:style_guide")).content.decode()

    for variant in ("dumbbell", "kettlebell", "runner"):
        assert f"ugg-spinner--{variant}" in content


@pytest.mark.django_db
def test_style_guide_expose_les_composants_de_seance(client, settings):
    """Règle de durée, cartes de format, contrôle segmenté, régions du corps (issue #26)."""
    settings.DEBUG = True

    content = client.get(reverse("core:style_guide")).content.decode()

    assert "ugg-ruler" in content
    assert "ugg-format" in content
    assert "ugg-hint__bubble" in content
    assert "ugg-segmented" in content
    assert "Haut du corps" in content


@pytest.mark.django_db
def test_style_guide_expose_une_icone_par_materiel(client, settings):
    """Issue #37 : une icône par valeur du référentiel Exercise.Equipment."""
    from exercises.models import Exercise

    settings.DEBUG = True

    content = client.get(reverse("core:style_guide")).content.decode()

    assert content.count("<svg") >= len(Exercise.Equipment.choices)
