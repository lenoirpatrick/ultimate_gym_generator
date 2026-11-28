"""Garde-fou sur la feuille de style compilée et publiée (issue #171)."""

import os
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from core import checks, stylesheet


def _ecrire(path: Path, contenu: str = "", mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contenu, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


@pytest.fixture
def projet(tmp_path: Path) -> Path:
    """Un projet minimal dont la feuille compilée est plus récente que ses sources."""
    _ecrire(tmp_path / "assets/css/components.css", ".a{}", mtime=1_000)
    _ecrire(tmp_path / "workouts/templates/workouts/liste.html", "<p></p>", mtime=1_000)
    _ecrire(tmp_path / stylesheet.COMPILED, "compilé", mtime=2_000)
    return tmp_path


@pytest.fixture
def publie(projet: Path, tmp_path: Path) -> Path:
    """STATIC_ROOT où `collectstatic` a recopié la feuille à l'identique."""
    static_root = tmp_path / "staticfiles"
    _ecrire(static_root / stylesheet.COLLECTED, "compilé")
    return static_root


# --------------------------------------------------------------------------- #
# Détection
# --------------------------------------------------------------------------- #


def test_une_feuille_a_jour_ne_signale_rien(projet):
    assert stylesheet.build_problems(projet) == []


def test_une_feuille_absente_demande_make_css(projet):
    (projet / stylesheet.COMPILED).unlink()

    [probleme] = stylesheet.build_problems(projet)

    assert "absente" in probleme
    assert "make css" in probleme


def test_un_gabarit_plus_recent_rend_la_feuille_perimee(projet):
    _ecrire(projet / "workouts/templates/workouts/liste.html", "<p>neuf</p>", mtime=3_000)

    [probleme] = stylesheet.build_problems(projet)

    assert "workouts/templates/workouts/liste.html" in probleme
    assert "make css" in probleme


def test_une_source_css_plus_recente_rend_la_feuille_perimee(projet):
    _ecrire(projet / "assets/css/components.css", ".b{}", mtime=3_000)

    [probleme] = stylesheet.build_problems(projet)

    assert "assets/css/components.css" in probleme


def test_au_dela_de_trois_sources_perimees_le_reste_est_compte(projet):
    for numero in range(5):
        _ecrire(projet / f"core/templates/core/g{numero}.html", "", mtime=3_000)

    [probleme] = stylesheet.build_problems(projet)

    assert "et 2 autre(s)" in probleme


def test_une_copie_publiee_identique_ne_signale_rien(projet, publie):
    assert stylesheet.publish_problems(projet, publie) == []


def test_une_copie_publiee_absente_demande_collectstatic(projet, tmp_path):
    [probleme] = stylesheet.publish_problems(projet, tmp_path / "vide")

    assert "collectstatic" in probleme


def test_une_copie_publiee_differente_demande_collectstatic(projet, publie):
    _ecrire(publie / stylesheet.COLLECTED, "ancienne")

    [probleme] = stylesheet.publish_problems(projet, publie)

    assert "collectstatic" in probleme


def test_sans_feuille_compilee_la_publication_ne_double_pas_le_message(projet, publie):
    (projet / stylesheet.COMPILED).unlink()

    assert stylesheet.publish_problems(projet, publie) == []


# --------------------------------------------------------------------------- #
# Contrôle système
# --------------------------------------------------------------------------- #


def test_le_controle_bloque_hors_debug(projet):
    (projet / stylesheet.COMPILED).unlink()

    with override_settings(BASE_DIR=projet, STYLESHEET_CHECK=True, DEBUG=False):
        [message] = checks.stylesheet_check()

    assert message.id == "core.E001"
    assert message.is_serious()


def test_le_controle_avertit_seulement_en_developpement(projet):
    (projet / stylesheet.COMPILED).unlink()

    with override_settings(BASE_DIR=projet, STYLESHEET_CHECK=True, DEBUG=True):
        [message] = checks.stylesheet_check()

    assert message.id == "core.W001"
    assert not message.is_serious()


def test_le_controle_se_desactive(projet):
    (projet / stylesheet.COMPILED).unlink()

    with override_settings(BASE_DIR=projet, STYLESHEET_CHECK=False, DEBUG=False):
        assert checks.stylesheet_check() == []


def test_le_controle_est_enregistre_pour_collectstatic():
    from django.core.checks import registry

    assert checks.stylesheet_check in registry.registry.get_checks()
    assert "staticfiles" in checks.stylesheet_check.tags


# --------------------------------------------------------------------------- #
# Démarrage (Gunicorn)
# --------------------------------------------------------------------------- #


def test_le_demarrage_passe_avec_une_feuille_compilee_et_publiee(projet, publie):
    with override_settings(BASE_DIR=projet, STATIC_ROOT=publie, STYLESHEET_CHECK=True, DEBUG=False):
        checks.guard_startup()


def test_le_demarrage_est_refuse_si_collectstatic_a_ete_oublie(projet, publie):
    _ecrire(publie / stylesheet.COLLECTED, "ancienne")

    with (
        override_settings(BASE_DIR=projet, STATIC_ROOT=publie, STYLESHEET_CHECK=True, DEBUG=False),
        pytest.raises(ImproperlyConfigured, match="collectstatic"),
    ):
        checks.guard_startup()


def test_le_demarrage_est_refuse_si_make_css_a_ete_oublie(projet, publie):
    _ecrire(projet / "assets/css/components.css", ".b{}", mtime=3_000)

    with (
        override_settings(BASE_DIR=projet, STATIC_ROOT=publie, STYLESHEET_CHECK=True, DEBUG=False),
        pytest.raises(ImproperlyConfigured, match="make css"),
    ):
        checks.guard_startup()


def test_le_refus_indique_comment_passer_outre(projet, tmp_path):
    with (
        override_settings(
            BASE_DIR=projet, STATIC_ROOT=tmp_path / "vide", STYLESHEET_CHECK=True, DEBUG=False
        ),
        pytest.raises(ImproperlyConfigured, match="DJANGO_STYLESHEET_CHECK=False"),
    ):
        checks.guard_startup()


@pytest.mark.parametrize(
    ("debug", "active"), [(True, True), (False, False)], ids=["debug", "desactive"]
)
def test_le_demarrage_n_est_pas_controle_en_debug_ni_desactive(projet, tmp_path, debug, active):
    (projet / stylesheet.COMPILED).unlink()

    with override_settings(
        BASE_DIR=projet, STATIC_ROOT=tmp_path / "vide", STYLESHEET_CHECK=active, DEBUG=debug
    ):
        checks.guard_startup()
