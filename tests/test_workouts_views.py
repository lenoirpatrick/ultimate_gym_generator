"""Écrans de séance : composition, historique, cloisonnement."""

import re
from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserEquipment
from exercises import translation
from exercises.models import Exercise, Favorite, Muscle, UnavailableExercise
from workouts import generator
from workouts.models import Workout, WorkoutExercise

pytestmark = pytest.mark.django_db


def payload(**overrides) -> dict:
    data = {
        "duration_minutes": "20",
        "workout_format": Workout.Format.CIRCUIT,
        "favorites_ratio": "25",
    }
    return data | overrides


def composer(client, **overrides):
    return client.post(reverse("workouts:create"), payload(**overrides), follow=True)


# --------------------------------------------------------------------------- #
# Accès
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("route", ["workouts:list", "workouts:create"])
def test_les_seances_exigent_une_authentification(client, route):
    response = client.get(reverse(route))

    assert response.status_code == 302
    assert reverse("accounts:login") in response.url


def test_l_historique_est_vide_au_depart(logged_client):
    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "Aucune séance" in content


# --------------------------------------------------------------------------- #
# Composition
# --------------------------------------------------------------------------- #


def test_une_seance_se_compose_et_s_affiche(logged_client, user):
    response = composer(logged_client)

    workout = Workout.objects.get(user=user)
    assert response.request["PATH_INFO"] == reverse("workouts:detail", args=[workout.pk])
    assert workout.items.exists()


def test_le_formulaire_annonce_le_materiel_pris_en_compte(logged_client, user):
    UserEquipment.objects.create(user=user, equipment="kettlebells", mode="fixed", weights=[16])

    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert "Kettlebell" in content
    assert reverse("accounts:equipment") in content


def test_sans_materiel_le_formulaire_le_dit(logged_client):
    """Mieux vaut l'annoncer que laisser croire à un catalogue complet."""
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert "Aucun matériel déclaré" in content


# --------------------------------------------------------------------------- #
# Matériel pris en compte : sélection directe, indépendante de la
# configuration (issue #32)
# --------------------------------------------------------------------------- #


def test_le_materiel_declare_se_coche_directement_dans_l_encart(logged_client, user):
    """Une vraie case à cocher, pas une étiquette en lecture seule."""
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])

    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert '<label class="ugg-filter__option ugg-filter__option--standalone">' in content
    assert 'type="checkbox" name="equipment" value="dumbbell"' in content


def test_le_materiel_declare_est_coche_par_defaut(logged_client, user):
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])

    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert 'value="dumbbell" id="id_equipment_0" checked' in content


def test_sans_materiel_configure_aucune_case_n_est_proposee(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert 'name="equipment"' not in content


def test_decocher_du_materiel_ecarte_ses_exercices_sans_toucher_la_configuration(
    logged_client, user
):
    """Décocher les haltères à la composition ne doit pas les retirer du profil."""
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])

    composer(logged_client, muscles=[], equipment=[])

    workout = Workout.objects.get(user=user)
    assert all(item.exercise.equipment != "dumbbell" for item in workout.items.all())
    assert UserEquipment.objects.filter(user=user, equipment="dumbbell").exists()


def test_un_materiel_coche_reste_utilise(logged_client, user):
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])

    composer(logged_client, muscles=[], equipment=["dumbbell"])

    workout = Workout.objects.get(user=user)
    assert workout.items.exists()


def test_une_demande_impossible_est_expliquee_dans_le_formulaire(logged_client, user):
    """Aucun exercice pour ce muscle sans matériel : il faut dire quoi changer."""
    from exercises.models import Muscle

    cou = Muscle.objects.get(slug="neck")
    response = logged_client.post(reverse("workouts:create"), payload(muscles=[str(cou.pk)]))

    assert response.status_code == 200
    assert "Élargis la sélection" in response.content.decode()
    assert not Workout.objects.filter(user=user).exists()


def test_le_formulaire_affiche_les_regions_du_corps(logged_client):
    """Découpage en quatre régions plutôt qu'une liste plate de dix-sept muscles."""
    content = logged_client.get(reverse("workouts:create")).content.decode()

    for region in ("Haut du corps", "Dos", "Tronc", "Bas du corps"):
        assert region in content


def test_chaque_region_propose_une_case_tout_selectionner(logged_client):
    """Issue #106 : cocher toute une région sans cocher chaque muscle un par un."""
    content = logged_client.get(reverse("workouts:create")).content.decode()

    # Une case par région (Haut du corps, Dos, Tronc, Bas du corps).
    assert content.count("data-muscle-region-toggle") == 4
    assert "Tout sélectionner : Haut du corps" in content

    # Pur raccourci d'interface, jamais une valeur du champ « muscles » :
    # sans `name`, elle ne peut pas voyager dans le POST.
    toggle_tag = re.search(r"<input[^>]*data-muscle-region-toggle[^>]*>", content).group()
    assert "name=" not in toggle_tag


def test_le_formulaire_affiche_une_bulle_d_aide_par_format(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert content.count("ugg-hint__bubble") == 4
    assert "Huit séries d&#x27;un seul exercice" in content


# --------------------------------------------------------------------------- #
# Ajustement des temps par format (issue #32)
# --------------------------------------------------------------------------- #


def test_le_declencheur_du_format_n_englobe_pas_le_panneau_de_temps(logged_client):
    """Un <summary> imbriqué dans le <label> du radio partage son clic avec lui :
    le panneau « Ajuster les réglages » doit rester hors du <label>."""
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert '<label class="ugg-format__select">' in content
    assert '<label class="ugg-format">' not in content
    assert '<div class="ugg-format">' in content


def test_le_panneau_de_temps_reste_un_declencheur_independant(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert content.count('<details class="ugg-format__tune">') == 4
    assert content.count("<summary>Ajuster les réglages</summary>") == 4


# --------------------------------------------------------------------------- #
# Pic de répétitions de la pyramide, réglable (issue #34)
# --------------------------------------------------------------------------- #


def test_le_pic_de_repetitions_n_apparait_que_pour_la_pyramide(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert content.count("Répétitions au pic") == 1
    assert 'name="reps_pyramid" value="12" min="6" max="20"' in content


def test_un_pic_personnalise_est_transmis_et_enregistre(logged_client, user):
    composer(
        logged_client,
        workout_format=Workout.Format.PYRAMID,
        reps_pyramid="8",
    )

    workout = Workout.objects.get(user=user)
    assert workout.peak_reps == 8
    assert max(workout.items.first().reps) == 8


def test_le_pic_d_un_format_non_retenu_n_empeche_pas_l_envoi(logged_client, user):
    """Régler la pyramide puis composer un Circuit ne doit pas être bloqué par elle."""
    composer(
        logged_client,
        workout_format=Workout.Format.CIRCUIT,
        reps_pyramid="9999",
    )

    assert Workout.objects.filter(user=user).exists()


# --------------------------------------------------------------------------- #
# Durée : paliers de 5 minutes, par défaut 30 (issue #32)
# --------------------------------------------------------------------------- #


def test_la_duree_propose_onze_paliers_de_cinq_en_cinq(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    for minutes in range(10, 61, 5):
        assert f'value="{minutes}"' in content


def test_le_hiit_est_le_type_de_travail_par_defaut(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert 'name="workout_format" value="hiit" id="id_workout_format_0" required checked' in content


def test_la_duree_par_defaut_est_trente_minutes(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert 'value="30" id="id_duration_minutes_4" required checked' in content


def test_le_libelle_de_duree_porte_l_unite(logged_client):
    """L'unité n'est plus répétée sur chacun des onze crans (CLAUDE.md § Socle mobile)."""
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert "Durée (minutes)" in content
    assert "10 min" not in content


def test_les_temps_personnalises_sont_transmis_et_enregistres(logged_client, user):
    composer(
        logged_client,
        workout_format=Workout.Format.HIIT,
        work_hiit="30",
        rest_hiit="45",
    )

    workout = Workout.objects.get(user=user)
    assert (workout.work_seconds, workout.rest_seconds) == (30, 45)
    assert workout.items.first().rest_seconds == 45


def test_les_temps_d_un_format_non_retenu_n_empechent_pas_l_envoi(logged_client, user):
    """Régler Tabata puis composer un Circuit ne doit pas être bloqué par Tabata."""
    composer(
        logged_client,
        workout_format=Workout.Format.CIRCUIT,
        work_tabata="9999",
        rest_tabata="-5",
    )

    assert Workout.objects.filter(user=user).exists()


def test_un_formulaire_invalide_ne_cree_rien(logged_client, user):
    response = logged_client.post(reverse("workouts:create"), payload(duration_minutes="7"))

    assert response.status_code == 200
    assert not Workout.objects.filter(user=user).exists()


# --------------------------------------------------------------------------- #
# Consultation
# --------------------------------------------------------------------------- #


def test_la_seance_affiche_son_deroule(logged_client, user):
    composer(logged_client, workout_format=Workout.Format.TABATA)
    workout = Workout.objects.get(user=user)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Bloc 1" in content
    # Le minutage doit être lisible d'un coup d'œil, entre deux séries.
    assert "20s" in content
    # L'unité reste en minuscule, isolée dans son propre élément (issue #108).
    assert '10<span class="ugg-set__unit">s</span> repos' in content


def test_la_seance_affiche_les_charges_proposees(logged_client, user):
    UserEquipment.objects.create(
        user=user, equipment="dumbbell", mode="fixed", weights=[10, 12, 14]
    )
    composer(logged_client, muscles=[])

    workout = Workout.objects.get(user=user)
    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "point de départ" in content


def test_l_historique_liste_les_seances(logged_client, user):
    composer(logged_client)

    content = logged_client.get(reverse("workouts:list")).content.decode()

    workout = Workout.objects.get(user=user)
    assert reverse("workouts:detail", args=[workout.pk]) in content


def test_la_carte_de_seance_a_deux_parties(logged_client, user):
    """Issue #107 : titre/date/favori/durée d'abord, muscles/matériel ensuite —
    le favori ne doit jamais se retrouver loin du titre, quelle que soit la
    largeur d'écran (plus de bascule `sm:`, contrairement à l'issue #35 suite)."""
    composer(logged_client)

    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "ugg-card grid gap-3 p-4" in content
    # Le favori est rendu dans le premier bloc (titre/date), pas dans le
    # second (muscles/matériel) : il précède la liste des muscles/« Tout le
    # corps » dans le document.
    assert content.index("aria-pressed") < content.index("Tout le corps")


def test_la_carte_de_seance_liste_le_materiel_utilise(logged_client, user):
    """Issue #107 : le matériel réellement utilisé, pas seulement les muscles."""
    composer(logged_client)

    workout = Workout.objects.get(user=user)
    used = {
        item.exercise.get_equipment_display() or "Poids du corps" for item in workout.items.all()
    }

    content = logged_client.get(reverse("workouts:list")).content.decode()

    for label in used:
        assert label in content


def test_le_materiel_de_la_carte_est_un_pictogramme(logged_client, user):
    """Issue #154 : une icône par matériel, son nom en infobulle et pour les lecteurs d'écran."""
    composer(logged_client)
    workout = Workout.objects.get(user=user)
    used = {item.exercise.equipment or "body only" for item in workout.items.all()}

    content = " ".join(logged_client.get(reverse("workouts:list")).content.decode().split())

    assert 'aria-label="Matériel utilisé"' in content
    assert content.count('class="ugg-equipment-badge"') == len(used)
    for value in used:
        label = Exercise.Equipment(value).label
        assert f'title="{label}"' in content
        assert f'<span class="sr-only">{label}</span>' in content
        # Plus d'étiquette en toutes lettres pour le matériel.
        assert f'<span class="ugg-tag">{label}</span>' not in content


def test_une_fiche_sans_materiel_compte_au_poids_du_corps(logged_client, user):
    exercise = Exercise.objects.first()
    exercise.equipment = ""
    exercise.save()
    workout = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=20)
    WorkoutExercise.objects.create(workout=workout, exercise=exercise, position=0)

    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert 'title="Poids du corps"' in content


def test_la_recherche_trouve_encore_une_seance_par_son_materiel(logged_client, user):
    exercise = Exercise.objects.exclude(equipment="").exclude(equipment="body only").first()
    workout = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=20)
    WorkoutExercise.objects.create(workout=workout, exercise=exercise, position=0)

    content = _liste(logged_client, q=exercise.get_equipment_display())

    assert _present(content, workout)


def test_la_seance_d_un_autre_utilisateur_est_introuvable(logged_client, staff_client, user):
    """Une séance ne se partage pas : elle n'est même pas visible."""
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    assert staff_client.get(reverse("workouts:detail", args=[workout.pk])).status_code == 404


def test_l_historique_est_cloisonne(logged_client, staff_client, user):
    composer(logged_client)

    content = staff_client.get(reverse("workouts:list")).content.decode()

    assert "Aucune séance" in content


# --------------------------------------------------------------------------- #
# Favori (issue #26)
# --------------------------------------------------------------------------- #


def test_une_seance_se_marque_favorite(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = logged_client.post(reverse("workouts:toggle_favorite", args=[workout.pk]))

    workout.refresh_from_db()
    assert workout.is_favorite is True
    assert 'aria-pressed="true"' in response.content.decode()


def test_la_bascule_favori_est_reversible(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    logged_client.post(reverse("workouts:toggle_favorite", args=[workout.pk]))
    logged_client.post(reverse("workouts:toggle_favorite", args=[workout.pk]))

    workout.refresh_from_db()
    assert workout.is_favorite is False


def test_la_bascule_favori_refuse_la_methode_get(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    assert (
        logged_client.get(reverse("workouts:toggle_favorite", args=[workout.pk])).status_code == 405
    )


def test_on_ne_bascule_pas_le_favori_d_un_autre(logged_client, staff_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = staff_client.post(reverse("workouts:toggle_favorite", args=[workout.pk]))

    assert response.status_code == 404
    assert not Workout.objects.get(pk=workout.pk).is_favorite


def test_le_filtre_favoris_ne_garde_que_les_seances_marquees(logged_client, user):
    composer(logged_client)
    composer(logged_client, workout_format=Workout.Format.TABATA)
    marque = Workout.objects.filter(user=user).first()
    logged_client.post(reverse("workouts:toggle_favorite", args=[marque.pk]))

    content = logged_client.get(reverse("workouts:list"), {"favoris": "1"}).content.decode()

    assert content.count(reverse("workouts:detail", args=[marque.pk])) >= 1
    autre = Workout.objects.filter(user=user).exclude(pk=marque.pk).first()
    assert reverse("workouts:detail", args=[autre.pk]) not in content


def test_sans_favori_le_filtre_invite_a_en_marquer_un(logged_client, user):
    composer(logged_client)

    content = logged_client.get(reverse("workouts:list"), {"favoris": "1"}).content.decode()

    assert "Aucun favori" in content


# --------------------------------------------------------------------------- #
# Nom (issue #28)
# --------------------------------------------------------------------------- #


def test_une_seance_sans_nom_affiche_le_format(logged_client, user):
    composer(logged_client, workout_format=Workout.Format.TABATA)
    workout = Workout.objects.get(user=user)

    assert workout.display_name == workout.get_format_display()

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()
    assert workout.get_format_display() in content


def test_le_titre_est_le_declencheur_du_renommage(logged_client, user):
    """Un clic sur le titre ouvre le panneau — pas de bouton « Renommer »
    séparé à chercher (issue #44 suite)."""
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert '<details class="ugg-disclosure ugg-disclosure--plain min-w-0 flex-1">' in content
    assert (
        f'<summary><h1 class="ugg-title text-3xl">{workout.display_name}</h1></summary>' in content
    )


def test_une_seance_se_renomme(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = logged_client.post(
        reverse("workouts:rename", args=[workout.pk]),
        {"name": "Jambes du lundi"},
        follow=True,
    )

    workout.refresh_from_db()
    assert workout.name == "Jambes du lundi"
    assert workout.display_name == "Jambes du lundi"
    assert "Jambes du lundi" in response.content.decode()


def test_le_nom_est_debarrasse_des_espaces_superflus(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "  Dos  "})

    workout.refresh_from_db()
    assert workout.name == "Dos"


def test_un_nom_vide_revient_au_format(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)
    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "Jambes"})

    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": ""})

    workout.refresh_from_db()
    assert workout.name == ""
    assert workout.display_name == workout.get_format_display()


def test_le_nom_est_tronque_a_la_longueur_maximale(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "x" * 200})

    workout.refresh_from_db()
    assert len(workout.name) == 80


def test_le_format_rejoint_les_etiquettes_quand_un_nom_est_defini(logged_client, user):
    composer(logged_client, workout_format=Workout.Format.TABATA)
    workout = Workout.objects.get(user=user)
    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "Jambes"})

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Jambes" in content
    assert workout.get_format_display() in content


def test_l_historique_affiche_le_nom_choisi(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)
    logged_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "Jambes"})

    content = logged_client.get(reverse("workouts:list")).content.decode()

    assert "Jambes" in content


def test_le_renommage_refuse_la_methode_get(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    assert logged_client.get(reverse("workouts:rename", args=[workout.pk])).status_code == 405


def test_on_ne_renomme_pas_la_seance_d_un_autre(logged_client, staff_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = staff_client.post(reverse("workouts:rename", args=[workout.pk]), {"name": "Piraté"})

    assert response.status_code == 404
    assert Workout.objects.get(pk=workout.pk).name == ""


def test_le_nom_saisi_a_la_creation_est_enregistre(logged_client, user):
    composer(logged_client, name="Jambes du lundi")
    workout = Workout.objects.get(user=user)

    assert workout.name == "Jambes du lundi"
    assert workout.display_name == "Jambes du lundi"


# --------------------------------------------------------------------------- #
# Récupération entre tours/blocs (issue #44 suite)
# --------------------------------------------------------------------------- #


def test_le_formulaire_propose_la_recuperation_par_format(logged_client):
    content = logged_client.get(reverse("workouts:create")).content.decode()

    assert 'name="recovery_circuit"' in content
    assert 'name="recovery_tabata"' in content
    assert 'name="recovery_pyramid"' in content


def test_la_recuperation_saisie_est_enregistree(logged_client, user):
    composer(logged_client, **{"recovery_circuit": "42"})
    workout = Workout.objects.get(user=user)

    assert workout.recovery_seconds == 42


def test_le_repos_entre_les_tours_est_une_regle_graduee(logged_client, user):
    """Six crans de 30 s à 3 min, dans l'encart des exercices — pas un champ
    libre ni un panneau repliable (issue #44 suite)."""
    workout = build_workout(user, Exercise.objects.get(slug="Barbell_Squat"))

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert content.count('name="recovery_seconds"') == len(generator.RECOVERY_RULER_SECONDS)
    for value in generator.RECOVERY_RULER_SECONDS:
        assert f'value="{value}"' in content


def test_le_repos_entre_les_tours_se_modifie(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = logged_client.post(
        reverse("workouts:recovery", args=[workout.pk]),
        {"recovery_seconds": "90"},
        follow=True,
    )

    workout.refresh_from_db()
    assert response.status_code == 200
    assert workout.recovery_seconds == 90
    assert re.search(r'value="90"\s*checked', response.content.decode())


def test_le_repos_entre_les_tours_est_borne(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    logged_client.post(reverse("workouts:recovery", args=[workout.pk]), {"recovery_seconds": "999"})
    workout.refresh_from_db()
    assert workout.recovery_seconds == 180

    logged_client.post(reverse("workouts:recovery", args=[workout.pk]), {"recovery_seconds": "5"})
    workout.refresh_from_db()
    assert workout.recovery_seconds == 30


def test_le_repos_hors_des_crans_retombe_sur_la_valeur_par_defaut_a_l_affichage(
    logged_client, user
):
    """La Pyramide n'a aucune récupération par défaut (0, hors plage) : la
    règle ne doit rien casser, elle affiche un repli sans rien enregistrer."""
    composer(logged_client, workout_format=Workout.Format.PYRAMID)
    workout = Workout.objects.get(user=user)
    assert workout.recovery_seconds == 0

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert re.search(rf'value="{generator.RECOVERY_RULER_DEFAULT}"\s*checked', content)
    workout.refresh_from_db()
    assert workout.recovery_seconds == 0


def test_le_repos_entre_les_tours_refuse_la_methode_get(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = logged_client.get(reverse("workouts:recovery", args=[workout.pk]))

    assert response.status_code == 405


def test_on_ne_modifie_pas_le_repos_entre_les_tours_d_une_seance_d_un_autre(
    logged_client, staff_client, user
):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = staff_client.post(
        reverse("workouts:recovery", args=[workout.pk]), {"recovery_seconds": "50"}
    )

    workout.refresh_from_db()
    assert response.status_code == 404
    assert workout.recovery_seconds != 50


# --------------------------------------------------------------------------- #
# Rafraîchissement et repos d'un exercice (issue #44)
# --------------------------------------------------------------------------- #


def test_un_exercice_de_seance_se_rafraichit(logged_client, user):
    from exercises.models import Muscle

    squat = Exercise.objects.get(slug="Barbell_Squat")
    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    item.refresh_from_db()
    assert response.status_code == 200
    assert item.exercise_id == bench.pk
    assert f'id="seance-exercice-{item.pk}"' in response.content.decode()


def _timeline(content: str) -> str:
    """Timeline du minuteur, consignes imbriquées comprises : les listes `<ol>`
    de consignes ferment avant elle, une expression non gourmande s'y arrêterait."""
    start = re.search(r'<ol[^>]*id="minuteur-timeline"', content)
    assert start, "timeline du minuteur absente"
    depth = 0
    for tag in re.finditer(r"<ol\b|</ol>", content[start.start() :]):
        depth += -1 if tag.group(0) == "</ol>" else 1
        if depth == 0:
            return content[start.start() : start.start() + tag.end()]
    raise AssertionError("timeline du minuteur non refermée")


def _timeline_oob(content: str) -> str:
    """Timeline du minuteur renvoyée hors cible (issue #130)."""
    timeline = _timeline(content)
    assert 'hx-swap-oob="true"' in timeline.split(">", 1)[0]
    return timeline


def test_changer_l_exercice_met_a_jour_la_timeline_du_minuteur(logged_client, user):
    """Lancée juste après, la séance doit dérouler le remplaçant, pas l'ancien (issue #130)."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    timeline = _timeline_oob(response.content.decode())
    assert "Dumbbell Bench Press" in timeline
    assert "Barbell Squat" not in timeline


def test_ecarter_l_exercice_met_a_jour_la_timeline_du_minuteur(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])
    timeline = _timeline_oob(logged_client.post(url).content.decode())

    assert "Dumbbell Bench Press" in timeline


def _toggle_pressed(content: str, exercise: Exercise) -> str | None:
    """État `aria-pressed` de la bascule favori d'un exercice, ou `None` sans bascule."""
    url = reverse("exercises:toggle_favorite", args=[exercise.pk])
    match = re.search(rf'aria-pressed="(\w+)"\s+hx-post="{re.escape(url)}"', content)
    return match.group(1) if match else None


def test_la_timeline_du_minuteur_porte_la_bascule_favori(logged_client, user):
    """Marquer un favori sans quitter la séance en cours (issue #183)."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    Favorite.objects.create(user=user, exercise=squat)
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert _toggle_pressed(_timeline(content), squat) == "true"
    assert 'id="minuteur-exercice-actuel-favori"' in content


def test_la_bascule_de_la_timeline_suit_un_exercice_non_favori(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert _toggle_pressed(_timeline(content), squat) == "false"


def test_changer_l_exercice_garde_les_favoris_de_la_timeline(logged_client, user):
    """La timeline renvoyée hors cible relit l'état favori de toutes ses lignes,
    pas seulement celui du remplaçant (issue #183)."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    autre = Exercise.objects.exclude(slug__in=["Barbell_Squat", "Dumbbell_Bench_Press"]).first()
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    WorkoutExercise.objects.create(
        workout=workout,
        position=2,
        block_index=0,
        block_label="Bloc 1",
        exercise=autre,
        rounds=3,
        reps=[10, 10, 10],
        rest_seconds=60,
    )
    Favorite.objects.create(user=user, exercise=autre)
    item = workout.items.get(position=1)

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    timeline = _timeline_oob(response.content.decode())
    assert _toggle_pressed(timeline, autre) == "true"


def test_les_consignes_de_la_timeline_renvoyee_ne_partent_pas_hors_cible(logged_client, user):
    """La timeline part entière hors cible ; ses lignes n'ont pas à le faire une seconde
    fois (issue #197) — elles héritaient du drapeau `oob` de la timeline."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    timeline = _timeline_oob(response.content.decode())
    assert 'id="minuteur-consignes-' in timeline
    assert timeline.count("hx-swap-oob") == 1


def test_la_timeline_de_la_page_n_est_pas_hors_cible(logged_client, user):
    """Rendue avec la page, la timeline est à sa place : pas de swap hors cible."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="minuteur-timeline"' in content
    assert "hx-swap-oob" not in content


def test_le_rafraichissement_signale_l_absence_d_alternative(logged_client, user):
    from exercises.models import Muscle

    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, bench)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    item.refresh_from_db()
    assert response.status_code == 200
    assert item.exercise_id == bench.pk
    assert "Aucun autre exercice disponible" in response.content.decode()


def test_le_rafraichissement_refuse_la_methode_get(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()

    response = logged_client.get(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    assert response.status_code == 405


def test_on_ne_rafraichit_pas_l_exercice_d_une_seance_d_un_autre(logged_client, staff_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()

    response = staff_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    item.refresh_from_db()
    assert response.status_code == 404
    assert item.exercise_id == squat.pk


# --------------------------------------------------------------------------- #
# Exercice écarté faute de matériel (issue #127)
# --------------------------------------------------------------------------- #


def test_le_deroule_propose_d_ecarter_un_exercice(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk]) in content


def test_un_exercice_ecarte_est_remplace_et_ne_revient_plus(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()
    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])

    response = logged_client.post(url)

    item.refresh_from_db()
    content = response.content.decode()
    assert response.status_code == 200
    assert item.exercise_id == bench.pk
    assert UnavailableExercise.objects.filter(user=user, exercise=squat).exists()
    assert "Barbell Squat » ne sera plus proposé" in content
    assert reverse("accounts:equipment") in content


def test_l_exclusion_est_enregistree_meme_sans_remplacant(logged_client, user):
    """Rien d'autre à proposer : l'exercice reste affiché, mais ne reviendra plus."""
    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, bench)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()
    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])

    response = logged_client.post(url)

    item.refresh_from_db()
    assert item.exercise_id == bench.pk
    assert UnavailableExercise.objects.filter(user=user, exercise=bench).exists()
    assert "Aucun autre exercice disponible" in response.content.decode()


def test_ecarter_deux_fois_le_meme_exercice_ne_duplique_rien(logged_client, user):
    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    workout = build_workout(user, bench)
    item = workout.items.first()
    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])

    logged_client.post(url)
    logged_client.post(url)

    assert UnavailableExercise.objects.filter(user=user, exercise=bench).count() == 1


def test_ecarter_un_exercice_refuse_la_methode_get(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()
    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])

    assert logged_client.get(url).status_code == 405


def test_on_n_ecarte_pas_l_exercice_d_une_seance_d_un_autre(logged_client, staff_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()
    url = reverse("workouts:exercise_unavailable", args=[workout.pk, item.pk])

    response = staff_client.post(url)

    assert response.status_code == 404
    assert not UnavailableExercise.objects.exists()


# --------------------------------------------------------------------------- #
# Favoris dans le déroulé (issue #64)
# --------------------------------------------------------------------------- #


def test_le_deroule_affiche_la_bascule_favori_d_un_exercice(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert reverse("exercises:toggle_favorite", args=[item.exercise_id]) in content


def test_le_favori_bascule_depuis_le_deroule(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)
    item = workout.items.first()

    response = logged_client.post(reverse("exercises:toggle_favorite", args=[item.exercise_id]))

    assert response.status_code == 200
    assert squat.favorited_by.filter(user=user).exists()


def test_le_rafraichissement_d_exercice_garde_l_etat_favori(logged_client, user):
    """`workout_exercise_refresh` remplace `item.exercise` : la bascule qu'il
    rend doit refléter l'état favori du nouvel exercice, pas planter faute
    d'attribut `is_favorite` (issue #64)."""
    from exercises.models import Muscle

    squat = Exercise.objects.get(slug="Barbell_Squat")
    UserEquipment.objects.create(user=user, equipment="dumbbell", mode="fixed", weights=[10])
    workout = build_workout(user, squat)
    workout.muscles.set(Muscle.objects.filter(slug="chest"))
    item = workout.items.first()

    response = logged_client.post(reverse("workouts:exercise_refresh", args=[workout.pk, item.pk]))

    item.refresh_from_db()
    assert response.status_code == 200
    assert (
        reverse("exercises:toggle_favorite", args=[item.exercise_id]) in response.content.decode()
    )


# --------------------------------------------------------------------------- #
# Suppression
# --------------------------------------------------------------------------- #


def test_une_seance_se_supprime(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    logged_client.post(reverse("workouts:delete", args=[workout.pk]))

    assert not Workout.objects.filter(pk=workout.pk).exists()


def test_la_suppression_refuse_la_methode_get(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    assert logged_client.get(reverse("workouts:delete", args=[workout.pk])).status_code == 405


def test_on_ne_supprime_pas_la_seance_d_un_autre(logged_client, staff_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    assert staff_client.post(reverse("workouts:delete", args=[workout.pk])).status_code == 404
    assert Workout.objects.filter(pk=workout.pk).exists()


def test_la_suppression_hors_htmx_redirige_vers_la_liste(logged_client, user):
    composer(logged_client)
    workout = Workout.objects.get(user=user)

    response = logged_client.post(reverse("workouts:delete", args=[workout.pk]))

    assert response.status_code == 302
    assert response.url == reverse("workouts:list")


# --------------------------------------------------------------------------- #
# Rappel d'un exercice (issue #30)
# --------------------------------------------------------------------------- #


def build_workout(user, exercise):
    """Séance à un seul exercice, construite directement — sans passer par le
    générateur — pour savoir précisément quelle fiche sera affichée."""
    workout = Workout.objects.create(
        user=user,
        duration_minutes=Workout.Duration.THIRTY,
        format=Workout.Format.CIRCUIT,
        planned_seconds=600,
    )
    WorkoutExercise.objects.create(
        workout=workout,
        position=1,
        block_index=0,
        block_label="Bloc 1",
        exercise=exercise,
        rounds=3,
        reps=[10, 10, 10],
        rest_seconds=60,
    )
    return workout


def test_un_exercice_documente_se_deplie_dans_la_seance(logged_client, user):
    """Cliquer sur l'exercice doit donner un rappel — consignes et images."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert '<details class="ugg-disclosure ugg-disclosure--plain">' in content
    assert "<summary>Barbell Squat</summary>" in content
    assert "Placer la barre sur les trapèzes" in content
    assert 'class="ugg-exercise__gallery' in content
    assert 'class="ugg-lightbox"' in content


def test_un_exercice_sans_documentation_reste_un_simple_texte(logged_client, user):
    """Sans consigne ni image, rien à déplier : pas de repli vide."""
    minimal = Exercise.objects.get(slug="Text_Only_Exercise")
    workout = build_workout(user, minimal)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert '<p class="font-semibold">Text Only Exercise</p>' in content
    # Le titre de la séance porte lui aussi un disclosure --plain (issue #44
    # suite) : on vérifie l'absence de celui, spécifique, de l'exercice.
    assert '<details class="ugg-disclosure ugg-disclosure--plain">' not in content


def test_le_rappel_privilegie_la_traduction(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    squat.instructions_fr = ["Consigne traduite en français."]
    squat.save()
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Consigne traduite en français." in content
    assert "Placer la barre sur les trapèzes" not in content


def test_le_reste_du_bloc_est_inchange(logged_client, user):
    """Le repli du nom ne doit pas déplacer le matériel ni la charge."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Barre" in content
    assert "10 · 10 · 10" in content


# --------------------------------------------------------------------------- #
# Traduction unitaire depuis la séance (issue #31)
# --------------------------------------------------------------------------- #


def test_sans_fournisseur_le_bouton_de_traduction_n_apparait_pas(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Traduire cette fiche" not in content


def test_avec_un_fournisseur_le_bouton_de_traduction_apparait(logged_client, user, monkeypatch):
    stub = type("Stub", (), {"generate": lambda self, prompt, **kwargs: "[]"})()
    monkeypatch.setattr("exercises.views.get_active_client", lambda: stub)
    monkeypatch.setattr("workouts.views.get_active_client", lambda: stub)

    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "Traduire cette fiche" in content
    assert reverse("exercises:translate", args=[squat.pk]) in content


# --------------------------------------------------------------------------- #
# Minuteur de séance (issue #35)
# --------------------------------------------------------------------------- #


def test_le_bouton_lancer_la_seance_apparait(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="lancer-seance"' in content
    assert "Lancer la séance" in content
    assert 'id="minuteur-modal"' in content
    assert "core/js/workout_timer.js" in content


def test_le_reglage_de_volume_est_present(logged_client, user):
    """Issue #99 : persistance et gain audio se vérifient au navigateur, pas ici."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="minuteur-volume"' in content
    assert 'type="range"' in content
    assert "Volume des bips" in content


def test_le_deroule_chronometre_est_transmis_en_json(logged_client, user):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="minuteur-donnees"' in content
    # Trois rounds de répétitions, un repos entre chacun sauf après le
    # dernier (issue #66, rien ne le suit) : cinq pas.
    assert content.count('"itemId"') == 5


def test_sans_exercice_le_bouton_de_lancement_n_apparait_pas(logged_client, user):
    """Une séance sans exercice ne peut rien chronométrer — le bouton serait mort."""
    workout = Workout.objects.create(
        user=user,
        duration_minutes=Workout.Duration.THIRTY,
        format=Workout.Format.CIRCUIT,
        planned_seconds=0,
    )

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="lancer-seance"' not in content
    assert 'id="minuteur-modal"' not in content


def test_le_panneau_du_tiers_bas_est_present(logged_client, user):
    """Issue #35 suite : l'exercice en cours se lit en grand au tiers bas de l'écran."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'id="minuteur-exercice-actuel"' in content
    assert 'id="minuteur-exercice-actuel-photo"' in content
    assert 'id="minuteur-exercice-actuel-nom"' in content
    assert 'id="minuteur-exercice-actuel-materiel"' in content
    assert 'id="minuteur-exercice-actuel-muscles"' in content


def test_la_timeline_porte_le_materiel_et_les_muscles_de_chaque_exercice(logged_client, user):
    """Le panneau du tiers bas relit ces attributs plutôt que de les dupliquer
    dans le JSON du minuteur (voir workout_timer.js)."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert f'data-item-id="{workout.items.first().pk}"' in content
    assert 'data-equipment="Barre"' in content
    assert "data-muscles=" in content


def test_la_timeline_porte_toutes_les_photos_d_un_exercice(logged_client, user):
    """Le panneau du tiers bas fait défiler les photos d'un exercice qui en
    compte plusieurs (issue #35 suite) — la timeline transmet la liste
    complète, séparée par « | », pas la seule première photo."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    assert len(squat.image_urls) == 2
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    expected = "|".join(squat.image_urls)
    assert f'data-photos="{expected}"' in content


def test_la_timeline_ne_porte_aucune_photo_sans_illustration(logged_client, user):
    minimal = Exercise.objects.get(slug="Text_Only_Exercise")
    workout = build_workout(user, minimal)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'data-photos=""' in content


# --------------------------------------------------------------------------- #
# Iconographie corporelle et unité de repos (issue #108)
# --------------------------------------------------------------------------- #


def test_l_unite_de_repos_reste_en_minuscule(logged_client, user):
    """Un « S » de repos en majuscule se confond avec une abréviation."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert '<span class="ugg-set__unit">s</span> repos' in content


def test_l_icone_corporelle_eclaire_la_region_sollicitee(logged_client, user):
    """Barbell_Squat ne cible que les quadriceps (bas du corps, fixture de test)."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    workout = build_workout(user, squat)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert 'aria-label="Muscles sollicités : Bas du corps"' in content
    assert "ugg-body-map__zone--active" in content


def test_l_icone_corporelle_est_absente_sans_muscle_mappe(logged_client, user):
    """Aucun muscle mappé à une région : rien à éclairer, plutôt qu'un
    rapprochement hasardeux (même principe que l'issue #82)."""
    minimal = Exercise.objects.get(slug="Text_Only_Exercise")
    workout = build_workout(user, minimal)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert "ugg-body-map" not in content


# --------------------------------------------------------------------------- #
# Recherche et filtres rapides de l'historique (issue #116)
# --------------------------------------------------------------------------- #


@pytest.fixture
def seances(user):
    """Une séance « bras » nommée et une séance « jambes » sans nom."""
    biceps = Muscle.objects.get_or_create(slug="biceps", defaults={"name": "Biceps"})[0]
    quads = Muscle.objects.get_or_create(slug="quadriceps", defaults={"name": "Quadriceps"})[0]
    bras = Workout.objects.create(
        user=user, format=Workout.Format.CIRCUIT, name="Pompes du matin", duration_minutes=20
    )
    bras.muscles.add(biceps)
    jambes = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=30)
    jambes.muscles.add(quads)
    return bras, jambes


def _liste(client, **params) -> str:
    return client.get(reverse("workouts:list"), params).content.decode()


def _present(content: str, workout: Workout) -> bool:
    return reverse("workouts:detail", args=[workout.pk]) in content


def test_la_recherche_porte_sur_le_nom(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, q="pompes")

    assert _present(content, bras)
    assert not _present(content, jambes)


def test_la_recherche_porte_sur_les_muscles(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, q="QUADRI")

    assert _present(content, jambes)
    assert not _present(content, bras)


def test_la_recherche_porte_sur_le_libelle_du_format(logged_client, seances):
    _, jambes = seances

    content = _liste(logged_client, q=jambes.get_format_display())

    assert _present(content, jambes)


def test_une_zone_rapide_restreint_aux_seances_concernees(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, zone="bras")

    assert _present(content, bras)
    assert not _present(content, jambes)


def test_plusieurs_zones_s_additionnent(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, zone=["bras", "jambes"])

    assert _present(content, bras)
    assert _present(content, jambes)


def test_zone_et_recherche_se_cumulent(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, zone="bras", q="quadri")

    assert not _present(content, bras)
    assert not _present(content, jambes)


def test_une_zone_inconnue_est_ignoree(logged_client, seances):
    bras, jambes = seances

    content = _liste(logged_client, zone="oreilles")

    assert _present(content, bras)
    assert _present(content, jambes)


def test_une_recherche_sans_resultat_le_dit(logged_client, seances):
    content = _liste(logged_client, q="introuvable")

    assert "Aucune séance trouvée" in content


def test_la_recherche_ne_voit_pas_les_seances_d_un_autre(logged_client, staff_client, seances):
    bras, _ = seances

    assert not _present(
        staff_client.get(reverse("workouts:list"), {"q": "pompes"}).content.decode(), bras
    )


def test_le_formulaire_propose_recherche_et_zones(logged_client):
    content = _liste(logged_client)

    assert 'name="q"' in content
    for zone in ("bras", "jambes", "dos", "abdos"):
        assert f'name="zone" value="{zone}"' in content


def test_la_selection_reste_cochee_apres_filtrage(logged_client, seances):
    content = _liste(logged_client, zone="dos", q="x")

    assert re.search(r'value="dos"\s+checked', content)
    assert 'value="x"' in content


# --------------------------------------------------------------------------- #
# Tri de l'historique par durée (issue #119)
# --------------------------------------------------------------------------- #


@pytest.fixture
def seances_de_durees(user):
    """Trois séances créées dans l'ordre courte, longue, moyenne."""
    return [
        Workout.objects.create(
            user=user, format=Workout.Format.CIRCUIT, duration_minutes=20, planned_seconds=seconds
        )
        for seconds in (600, 3000, 1800)
    ]


def _ordre(content: str, workouts: list[Workout]) -> list[Workout]:
    return sorted(workouts, key=lambda w: content.index(reverse("workouts:detail", args=[w.pk])))


def test_l_historique_reste_trie_par_date_par_defaut(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    assert _ordre(_liste(logged_client), seances_de_durees) == [moyenne, longue, courte]


def test_l_historique_se_trie_par_duree_croissante(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _liste(logged_client, tri="courtes")

    assert _ordre(content, seances_de_durees) == [courte, moyenne, longue]


def test_l_historique_se_trie_par_duree_decroissante(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _liste(logged_client, tri="longues")

    assert _ordre(content, seances_de_durees) == [longue, moyenne, courte]


def test_a_duree_egale_la_plus_recente_passe_en_tete(logged_client, user):
    ancienne, recente = (
        Workout.objects.create(
            user=user, format=Workout.Format.HIIT, duration_minutes=20, planned_seconds=1200
        )
        for _ in range(2)
    )

    content = _liste(logged_client, tri="courtes")

    assert _ordre(content, [ancienne, recente]) == [recente, ancienne]


def test_un_tri_inconnu_retombe_sur_la_date(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _liste(logged_client, tri="alphabetique")

    assert _ordre(content, seances_de_durees) == [moyenne, longue, courte]
    assert re.search(r'value="recentes"\s+checked', content)


def test_l_historique_se_trie_par_derniere_execution(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees
    courte.last_performed_at = timezone.now() - timedelta(days=1)
    longue.last_performed_at = timezone.now() - timedelta(days=5)
    courte.save()
    longue.save()

    content = _liste(logged_client, tri="faites")

    # Jamais exécutée : en fin de liste, quelle que soit sa date de création.
    assert _ordre(content, seances_de_durees) == [courte, longue, moyenne]
    assert re.search(r'value="faites"\s+checked', content)


def test_le_tri_se_cumule_avec_les_zones(logged_client, user, seances):
    bras, jambes = seances
    bras.planned_seconds, jambes.planned_seconds = 2400, 600
    bras.save()
    jambes.save()

    content = _liste(logged_client, tri="courtes", zone="bras")

    assert _present(content, bras)
    assert not _present(content, jambes)
    assert re.search(r'value="courtes"\s+checked', content)


# --------------------------------------------------------------------------- #
# Date de dernière exécution (issue #120)
# --------------------------------------------------------------------------- #


def _performed_url(workout: Workout) -> str:
    return reverse("workouts:performed", args=[workout.pk])


def test_une_seance_neuve_n_a_jamais_ete_executee(logged_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=20)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert workout.last_performed_at is None
    assert "Jamais exécutée" in content


def test_la_fin_du_minuteur_enregistre_la_date(logged_client, user):
    workout = build_workout(user, Exercise.objects.first())  # trois efforts

    response = logged_client.post(_performed_url(workout), {"done": 3})

    workout.refresh_from_db()
    assert response.status_code == 200
    assert workout.last_performed_at is not None
    assert 'id="derniere-execution"' in response.content.decode()
    assert 'data-counted="true"' in response.content.decode()
    assert "Dernière exécution" in response.content.decode()


def test_une_nouvelle_execution_remplace_la_precedente(logged_client, user):
    ancienne = timezone.now() - timedelta(days=3)
    workout = build_workout(user, Exercise.objects.first())
    workout.last_performed_at = ancienne
    workout.save()

    logged_client.post(_performed_url(workout), {"done": 3})

    workout.refresh_from_db()
    assert workout.last_performed_at > ancienne


def test_une_seance_aux_efforts_majoritairement_passes_n_est_pas_comptee(logged_client, user):
    workout = build_workout(user, Exercise.objects.first())  # trois efforts

    response = logged_client.post(_performed_url(workout), {"done": 1})

    workout.refresh_from_db()
    assert workout.last_performed_at is None
    assert 'data-counted="false"' in response.content.decode()
    assert "Jamais exécutée" in response.content.decode()


def test_une_execution_non_comptee_conserve_la_date_precedente(logged_client, user):
    ancienne = timezone.now() - timedelta(days=3)
    workout = build_workout(user, Exercise.objects.first())
    workout.last_performed_at = ancienne
    workout.save()

    logged_client.post(_performed_url(workout), {"done": 0})

    workout.refresh_from_db()
    assert workout.last_performed_at == ancienne


@pytest.mark.parametrize("done", ["", "abc", "-5"])
def test_un_decompte_absent_ou_invalide_ne_compte_pas(logged_client, user, done):
    workout = build_workout(user, Exercise.objects.first())

    logged_client.post(_performed_url(workout), {"done": done})

    workout.refresh_from_db()
    assert workout.last_performed_at is None


def test_l_execution_exige_un_post(logged_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=20)

    assert logged_client.get(_performed_url(workout)).status_code == 405


def test_l_execution_d_une_seance_d_un_autre_est_refusee(staff_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.HIIT, duration_minutes=20)

    assert staff_client.post(_performed_url(workout), {"done": 3}).status_code == 404
    workout.refresh_from_db()
    assert workout.last_performed_at is None


def test_le_minuteur_connait_l_adresse_d_enregistrement(logged_client, user):
    exercise = Exercise.objects.first()
    workout = build_workout(user, exercise)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert f'data-performed-url="{_performed_url(workout)}"' in content


def test_l_historique_affiche_la_date_de_derniere_execution(logged_client, user):
    Workout.objects.create(
        user=user,
        format=Workout.Format.HIIT,
        duration_minutes=20,
        last_performed_at=timezone.make_aware(datetime(2026, 10, 3, 18, 0)),
    )

    assert "Faite le" in _liste(logged_client)
    assert "3 octobre 2026" in _liste(logged_client)


# --------------------------------------------------------------------------- #
# Séparateur ajustable du minuteur (issue #121)
# --------------------------------------------------------------------------- #


def test_le_minuteur_porte_un_separateur_accessible(logged_client, user):
    workout = build_workout(user, Exercise.objects.first())

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    separateur = re.search(r'<div class="ugg-timer__splitter"[^>]*>', content).group(0)
    assert 'role="separator"' in separateur
    assert 'tabindex="0"' in separateur
    assert 'aria-controls="minuteur-colonne-principale"' in separateur
    assert 'id="minuteur-colonne-principale"' in content


# --------------------------------------------------------------------------- #
# Filtres rapides par durée (issue #153)
# --------------------------------------------------------------------------- #


def test_l_historique_propose_les_tranches_de_duree(logged_client, seances_de_durees):
    content = _liste(logged_client)

    for label in ("≤ 20 min", "21 à 40 min", "&gt; 40 min"):
        assert label in content
    assert 'name="duree"' in content


def test_une_tranche_de_duree_restreint_l_historique(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _liste(logged_client, duree="moyenne")

    assert _present(content, moyenne)
    assert not _present(content, courte)
    assert not _present(content, longue)


def test_plusieurs_tranches_s_additionnent(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _liste(logged_client, duree=["courte", "longue"])

    assert _present(content, courte)
    assert _present(content, longue)
    assert not _present(content, moyenne)


@pytest.mark.parametrize(
    ("seconds", "tranche"),
    [(1200, "courte"), (1210, "courte"), (1240, "moyenne"), (2400, "moyenne"), (2460, "longue")],
)
def test_les_bornes_suivent_la_duree_affichee(logged_client, user, seconds, tranche):
    """20 min 10 s s'affiche « 20 min » : la séance doit tomber dans « ≤ 20 min »."""
    workout = Workout.objects.create(
        user=user, format=Workout.Format.HIIT, duration_minutes=20, planned_seconds=seconds
    )

    for key in ("courte", "moyenne", "longue"):
        assert _present(_liste(logged_client, duree=key), workout) is (key == tranche)


def test_duree_et_zone_se_cumulent(logged_client, seances):
    bras, jambes = seances
    bras.planned_seconds, jambes.planned_seconds = 2400, 600
    bras.save()
    jambes.save()

    content = _liste(logged_client, zone="bras", duree="courte")

    assert not _present(content, bras)
    assert not _present(content, jambes)
    assert "Aucune séance trouvée" in content


def test_une_tranche_inconnue_est_ignoree(logged_client, seances_de_durees):
    content = _liste(logged_client, duree="eternelle")

    for workout in seances_de_durees:
        assert _present(content, workout)


def test_la_tranche_choisie_reste_cochee(logged_client, seances_de_durees):
    content = " ".join(_liste(logged_client, duree="longue").split())

    assert 'value="longue" checked' in content


# --------------------------------------------------------------------------- #
# Traduction automatique des consignes à l'affichage (issue #155)
# --------------------------------------------------------------------------- #


def _avec_fournisseur(monkeypatch):
    stub = type("Stub", (), {"generate": lambda self, prompt, **kwargs: "[]"})()
    monkeypatch.setattr("workouts.views.get_active_client", lambda: stub)


def _traduire_avec(monkeypatch, reponse):
    """Remplace l'appel IA : `reponse` est une liste, ou une exception à lever."""
    appels = []

    def traduire(instructions):
        appels.append(instructions)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    monkeypatch.setattr("workouts.views.translation.translate_or_raise", traduire)
    return appels


def seance_a_traduire(user):
    """Squat deux fois (deux lignes) puis développé couché, tous en anglais."""
    squat = Exercise.objects.get(slug="Barbell_Squat")
    bench = Exercise.objects.get(slug="Dumbbell_Bench_Press")
    workout = build_workout(user, squat)
    for position, exercise in ((2, bench), (3, squat)):
        WorkoutExercise.objects.create(
            workout=workout,
            position=position,
            block_index=0,
            block_label="Bloc 1",
            exercise=exercise,
            rounds=3,
            reps=[10, 10, 10],
            rest_seconds=60,
        )
    return workout, squat, bench


def _etape(client, workout, **etat) -> str:
    return client.post(reverse("workouts:translate_next", args=[workout.pk]), etat).content.decode()


def test_la_file_de_traduction_attend_les_conseils(logged_client, user, monkeypatch):
    """Jamais deux appels IA à la fois : la file part après les conseils du coach."""
    _avec_fournisseur(monkeypatch)
    workout, _squat, _bench = seance_a_traduire(user)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert reverse("workouts:translate_next", args=[workout.pk]) in content
    assert 'hx-trigger="htmx:afterRequest from:#conseils-seance once"' in content
    assert 'id="conseils-seance"' in content
    # Deux exercices distincts, même si le squat revient deux fois.
    assert '"done": 0, "total": 2' in content
    assert "0 / 2" in content


def test_sans_fournisseur_aucune_file_de_traduction(logged_client, user):
    workout, _squat, _bench = seance_a_traduire(user)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert reverse("workouts:translate_next", args=[workout.pk]) not in content


def test_une_seance_deja_traduite_n_a_pas_de_file(logged_client, user, monkeypatch):
    _avec_fournisseur(monkeypatch)
    workout, _squat, _bench = seance_a_traduire(user)
    Exercise.objects.exclude(instructions=[]).update(instructions_fr=["Déjà traduit."])

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    assert reverse("workouts:translate_next", args=[workout.pk]) not in content


def test_une_etape_traduit_un_seul_exercice_dans_l_ordre_du_deroule(
    logged_client, user, monkeypatch
):
    workout, squat, _bench = seance_a_traduire(user)
    appels = _traduire_avec(monkeypatch, ["Un.", "Deux.", "Trois."])

    _etape(logged_client, workout, done=0, total=2)

    assert appels == [squat.instructions]
    squat.refresh_from_db()
    assert squat.instructions_fr == ["Un.", "Deux.", "Trois."]


def test_l_etape_remplace_le_rappel_et_les_consignes_du_minuteur(logged_client, user, monkeypatch):
    workout, squat, _bench = seance_a_traduire(user)
    _traduire_avec(monkeypatch, ["Un.", "Deux.", "Trois."])
    lignes = list(workout.items.filter(exercise=squat))

    content = " ".join(_etape(logged_client, workout, done=0, total=2).split())

    assert f'<div id="exercise-{squat.pk}-description" hx-swap-oob="true">' in content
    assert "<li>Un.</li>" in content
    # Une fois par ligne de séance qui emploie l'exercice traduit.
    for ligne in lignes:
        assert f'id="minuteur-consignes-{ligne.pk}" hidden hx-swap-oob="true"' in content
    # Plus de bouton manuel sur une fiche désormais traduite.
    assert "Traduire cette fiche" not in content


def test_l_etape_relance_la_file_tant_qu_il_reste_a_traduire(logged_client, user, monkeypatch):
    workout, _squat, _bench = seance_a_traduire(user)
    _traduire_avec(monkeypatch, ["Un.", "Deux.", "Trois."])

    content = _etape(logged_client, workout, done=0, total=2)

    assert 'hx-trigger="load"' in content
    assert '"done": 1, "total": 2' in content
    assert "1 / 2" in content


def test_la_derniere_etape_retire_la_file(logged_client, user, monkeypatch):
    workout, squat, bench = seance_a_traduire(user)
    squat.instructions_fr = ["Déjà traduit."]
    squat.save()
    _traduire_avec(monkeypatch, ["Traduit."])

    content = _etape(logged_client, workout, done=1, total=2)

    assert f'id="exercise-{bench.pk}-description" hx-swap-oob="true"' in content
    assert reverse("workouts:translate_next", args=[workout.pk]) not in content


def test_un_echec_arrete_la_file_sans_message(logged_client, user, monkeypatch):
    """Un habillage, comme les conseils : aucune alerte devant une séance prête."""
    workout, squat, _bench = seance_a_traduire(user)
    _traduire_avec(monkeypatch, translation.TranslationError("Passerelle occupée."))

    response = logged_client.post(reverse("workouts:translate_next", args=[workout.pk]))

    assert response.status_code == 200
    assert response.content == b""
    squat.refresh_from_db()
    assert squat.instructions_fr == []


def test_plus_rien_a_traduire_ne_sollicite_pas_l_ia(logged_client, user, monkeypatch):
    workout, _squat, _bench = seance_a_traduire(user)
    Exercise.objects.exclude(instructions=[]).update(instructions_fr=["Déjà traduit."])
    appels = _traduire_avec(monkeypatch, ["Traduit."])

    response = logged_client.post(reverse("workouts:translate_next", args=[workout.pk]))

    assert appels == []
    assert response.content == b""


def test_la_traduction_automatique_refuse_la_methode_get(logged_client, user):
    workout, _squat, _bench = seance_a_traduire(user)

    response = logged_client.get(reverse("workouts:translate_next", args=[workout.pk]))

    assert response.status_code == 405


def test_on_ne_traduit_pas_la_seance_d_un_autre(logged_client, staff, user):
    workout, _squat, _bench = seance_a_traduire(staff)

    response = logged_client.post(reverse("workouts:translate_next", args=[workout.pk]))

    assert response.status_code == 404


def test_la_timeline_du_minuteur_porte_un_id_par_ligne(logged_client, user):
    workout, _squat, _bench = seance_a_traduire(user)

    content = logged_client.get(reverse("workouts:detail", args=[workout.pk])).content.decode()

    for ligne in workout.items.all():
        assert f'id="minuteur-consignes-{ligne.pk}"' in content


# --------------------------------------------------------------------------- #
# Suppression depuis la liste (issue #167)
# --------------------------------------------------------------------------- #


def _supprimer_depuis_liste(client, workout: Workout, **criteres) -> str:
    response = client.post(
        reverse("workouts:delete", args=[workout.pk]), criteres, HTTP_HX_REQUEST="true"
    )
    assert response.status_code == 200
    return response.content.decode()


def test_chaque_carte_propose_la_suppression(logged_client, seances):
    content = _liste(logged_client)

    for workout in seances:
        assert reverse("workouts:delete", args=[workout.pk]) in content
    assert 'hx-include="#filtre-seances"' in content
    assert 'id="filtre-seances"' in content
    assert "hx-confirm=" in content


def test_supprimer_depuis_la_liste_rend_la_liste_sans_la_seance(logged_client, seances):
    bras, jambes = seances

    content = _supprimer_depuis_liste(logged_client, bras)

    assert not Workout.objects.filter(pk=bras.pk).exists()
    assert not _present(content, bras)
    assert _present(content, jambes)
    assert "Séance « Pompes du matin » supprimée." in content
    # Le fragment seul, pas la page entière.
    assert "<html" not in content


def test_supprimer_depuis_la_liste_garde_les_criteres_courants(logged_client, seances_de_durees):
    courte, longue, moyenne = seances_de_durees

    content = _supprimer_depuis_liste(logged_client, courte, duree="longue")

    assert _present(content, longue)
    assert not _present(content, moyenne)


def test_supprimer_la_derniere_seance_affiche_l_etat_vide(logged_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.CIRCUIT, duration_minutes=20)

    content = _supprimer_depuis_liste(logged_client, workout)

    assert "Aucune séance" in content
    assert "supprimée." in content


def test_supprimer_depuis_la_liste_n_affiche_pas_de_message_au_chargement_suivant(
    logged_client, seances
):
    bras, _jambes = seances

    _supprimer_depuis_liste(logged_client, bras)

    assert "Séance supprimée." not in _liste(logged_client)
