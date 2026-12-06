"""Note d'une séance, de 0 à 5 étoiles (issue #191)."""

import re

import pytest
from django.urls import reverse

from workouts.models import Workout


@pytest.fixture
def seance(user):
    return Workout.objects.create(
        user=user, format=Workout.Format.CIRCUIT, duration_minutes=20, planned_seconds=1200
    )


def _noter(client, workout: Workout, note, **headers):
    return client.post(reverse("workouts:rate", args=[workout.pk]), {"note": note}, **headers)


def _coche(content: str) -> str | None:
    match = re.search(r'name="note" value="(\d)" id="note-seance-\d" checked', content)
    return match.group(1) if match else None


def test_une_seance_n_est_pas_notee_par_defaut(seance):
    assert seance.rating == 0
    assert seance.rating_stars == [(n, False) for n in range(1, 6)]


def test_les_etoiles_se_remplissent_jusqu_a_la_note(seance):
    seance.rating = 3

    assert seance.rating_stars == [(1, True), (2, True), (3, True), (4, False), (5, False)]


@pytest.mark.parametrize("note", [0, 1, 5])
def test_une_seance_se_note(logged_client, seance, note):
    response = _noter(logged_client, seance, note, HTTP_HX_REQUEST="true")

    seance.refresh_from_db()
    assert response.status_code == 200
    assert seance.rating == note
    assert _coche(response.content.decode()) == str(note)


def test_noter_zero_retire_la_note(logged_client, seance):
    _noter(logged_client, seance, 4)
    _noter(logged_client, seance, 0)

    seance.refresh_from_db()
    assert seance.rating == 0


@pytest.mark.parametrize("note", ["6", "-1", "trois", ""])
def test_une_note_hors_bornes_est_refusee(logged_client, seance, note):
    seance.rating = 2
    seance.save()

    response = _noter(logged_client, seance, note)

    seance.refresh_from_db()
    assert response.status_code == 400
    assert seance.rating == 2


def test_hors_htmx_la_note_ramene_a_la_seance(logged_client, seance):
    response = _noter(logged_client, seance, 4)

    assert response.status_code == 302
    assert response.url == reverse("workouts:detail", args=[seance.pk])


def test_la_note_refuse_la_methode_get(logged_client, seance):
    assert logged_client.get(reverse("workouts:rate", args=[seance.pk])).status_code == 405


def test_on_ne_note_pas_la_seance_d_un_autre(staff_client, seance):
    response = _noter(staff_client, seance, 5)

    seance.refresh_from_db()
    assert response.status_code == 404
    assert seance.rating == 0


def test_l_ecran_de_detail_porte_la_note(logged_client, seance):
    seance.rating = 4
    seance.save()

    content = logged_client.get(reverse("workouts:detail", args=[seance.pk])).content.decode()

    assert reverse("workouts:rate", args=[seance.pk]) in content
    assert _coche(content) == "4"
    assert "Sans note" in content


def test_l_ecran_de_detail_coche_sans_note_par_defaut(logged_client, seance):
    content = logged_client.get(reverse("workouts:detail", args=[seance.pk])).content.decode()

    assert _coche(content) == "0"


def test_la_carte_d_historique_affiche_la_note(logged_client, seance):
    seance.rating = 4
    seance.save()

    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert 'aria-label="Note : 4 sur 5"' in content


def test_la_carte_d_historique_n_affiche_rien_sans_note(logged_client, seance):
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "ugg-rating-stars" not in content


def test_l_historique_se_trie_par_note(logged_client, user):
    sans_note, moyenne, meilleure = (
        Workout.objects.create(
            user=user,
            format=Workout.Format.HIIT,
            duration_minutes=20,
            planned_seconds=1200,
            rating=rating,
        )
        for rating in (0, 3, 5)
    )

    content = logged_client.get(reverse("workouts:list"), {"tri": "notees"}).content.decode()

    def position(workout: Workout) -> int:
        return content.index(reverse("workouts:detail", args=[workout.pk]))

    assert position(meilleure) < position(moyenne) < position(sans_note)
    assert re.search(r'value="notees"\s+checked', content)
