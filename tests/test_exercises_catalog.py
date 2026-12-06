"""Import du catalogue : fidélité des données, idempotence, découpage en lots."""

import importlib
import json

import pytest

from exercises import catalog
from exercises.models import Exercise, Muscle

pytestmark = pytest.mark.django_db

# La source de test contient 4 exercices — voir tests/fixtures/exercises.json.
TOTAL = 4


# --------------------------------------------------------------------------- #
# Fidélité des données importées
# --------------------------------------------------------------------------- #


def test_le_catalogue_est_charge_en_entier():
    assert Exercise.objects.count() == TOTAL


def test_un_exercice_conserve_ses_attributs():
    squat = Exercise.objects.get(slug="Barbell_Squat")

    assert squat.name == "Barbell Squat"
    assert squat.category == Exercise.Category.STRENGTH
    assert squat.level == Exercise.Level.BEGINNER
    assert squat.force == Exercise.Force.PUSH
    assert squat.mechanic == Exercise.Mechanic.COMPOUND
    assert squat.equipment == Exercise.Equipment.BARBELL
    assert len(squat.instructions) == 3
    assert squat.images == ["Barbell_Squat/0.jpg", "Barbell_Squat/1.jpg"]


def test_les_muscles_sont_rattaches_par_role():
    squat = Exercise.objects.get(slug="Barbell_Squat")

    assert [m.slug for m in squat.primary_muscles.all()] == ["quadriceps"]
    assert sorted(m.slug for m in squat.secondary_muscles.all()) == ["glutes", "hamstrings"]


def test_les_muscles_portent_un_libelle_francais():
    assert Muscle.objects.get(slug="hamstrings").name == "Ischio-jambiers"


def test_un_champ_absent_de_la_source_reste_vide():
    """Une trentaine d'exercices n'ont ni type d'effort ni matériel déclaré."""
    etirement = Exercise.objects.get(slug="Calf_Stretch")

    assert etirement.force == ""
    assert etirement.mechanic == ""
    assert etirement.equipment == ""
    assert etirement.secondary_muscles.count() == 0


def test_un_exercice_sans_muscle_ni_consigne_est_accepte():
    minimal = Exercise.objects.get(slug="Text_Only_Exercise")

    assert minimal.instructions == []
    assert minimal.images == []
    assert minimal.primary_muscles.count() == 0


def test_le_catalogue_se_filtre_par_muscle_et_materiel():
    """C'est l'usage que fera la génération de programmes."""
    trouves = Exercise.objects.filter(primary_muscles__slug="chest", equipment="dumbbell")

    assert [e.slug for e in trouves] == ["Dumbbell_Bench_Press"]


# --------------------------------------------------------------------------- #
# Idempotence
# --------------------------------------------------------------------------- #


def test_un_second_import_ne_duplique_rien():
    catalog.import_all()

    assert Exercise.objects.count() == TOTAL
    assert Muscle.objects.get(slug="quadriceps").exercises_as_primary.count() == 1


def test_un_second_import_met_a_jour_les_fiches_existantes():
    Exercise.objects.filter(slug="Barbell_Squat").update(name="Nom obsolète")

    catalog.import_all()

    assert Exercise.objects.get(slug="Barbell_Squat").name == "Barbell Squat"


# --------------------------------------------------------------------------- #
# Découpage en lots
# --------------------------------------------------------------------------- #


@pytest.mark.empty_catalog
def test_un_lot_n_importe_que_sa_tranche():
    atteint = catalog.import_batch(offset=0, size=2)

    assert atteint == 2
    assert Exercise.objects.count() == 2


@pytest.mark.empty_catalog
def test_les_lots_successifs_couvrent_tout_le_catalogue():
    offset = 0
    while offset < TOTAL:
        offset = catalog.import_batch(offset, size=2)

    assert offset == TOTAL
    assert Exercise.objects.count() == TOTAL


@pytest.mark.empty_catalog
def test_un_offset_au_dela_de_la_source_ne_fait_rien():
    assert catalog.import_batch(offset=9999) == TOTAL
    assert Exercise.objects.count() == 0


@pytest.mark.empty_catalog
def test_la_progression_se_mesure_sur_la_base():
    assert catalog.progress() == catalog.Progress(imported=0, total=TOTAL)
    assert catalog.is_loaded() is False

    catalog.import_batch(offset=0, size=2)

    progression = catalog.progress()
    assert progression.imported == 2
    assert progression.percent == 50
    assert progression.done is False


def test_le_catalogue_complet_est_signale_comme_charge():
    assert catalog.is_loaded() is True
    assert catalog.progress().percent == 100


# --------------------------------------------------------------------------- #
# Source absente ou illisible
# --------------------------------------------------------------------------- #


@pytest.mark.empty_catalog
def test_une_source_absente_donne_un_message_actionnable(settings, tmp_path):
    settings.EXERCISES_SOURCE = str(tmp_path / "introuvable.json")

    with pytest.raises(catalog.CatalogError, match="introuvable"):
        catalog.entries()


@pytest.mark.empty_catalog
def test_une_source_illisible_est_signalee(settings, tmp_path):
    source = tmp_path / "casse.json"
    source.write_text("{ pas du json", encoding="utf-8")
    settings.EXERCISES_SOURCE = str(source)

    with pytest.raises(catalog.CatalogError, match="illisible"):
        catalog.entries()


@pytest.mark.empty_catalog
def test_une_source_qui_n_est_pas_une_liste_est_refusee(settings, tmp_path):
    source = tmp_path / "objet.json"
    source.write_text(json.dumps({"exercices": []}), encoding="utf-8")
    settings.EXERCISES_SOURCE = str(source)

    with pytest.raises(catalog.CatalogError, match="liste"):
        catalog.entries()


@pytest.mark.empty_catalog
def test_sans_source_lisible_l_application_n_est_pas_bloquee(settings, tmp_path):
    """Un amorçage impossible ne doit pas enfermer l'utilisateur sur l'écran de chargement."""
    settings.EXERCISES_SOURCE = str(tmp_path / "introuvable.json")

    assert catalog.is_loaded() is True


@pytest.mark.empty_catalog
def test_un_muscle_inconnu_de_la_traduction_est_conserve(settings, tmp_path):
    """Une source ultérieure peut introduire un groupe musculaire : il ne doit pas être perdu."""
    source = tmp_path / "nouveau.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "Grip_Crush",
                    "name": "Grip Crush",
                    "category": "strength",
                    "level": "beginner",
                    "primaryMuscles": ["fingers"],
                }
            ]
        ),
        encoding="utf-8",
    )
    settings.EXERCISES_SOURCE = str(source)

    catalog.import_all()

    muscle = Exercise.objects.get(slug="Grip_Crush").primary_muscles.get()
    assert muscle.slug == "fingers"
    assert muscle.name == "fingers"


@pytest.mark.empty_catalog
def test_une_entree_sans_identifiant_est_ignoree(settings, tmp_path):
    """Une ligne inexploitable ne doit pas interrompre l'import des suivantes."""
    source = tmp_path / "bancal.json"
    source.write_text(
        json.dumps(
            [
                {"category": "strength", "level": "beginner"},
                {"id": "Valide", "name": "Valide", "category": "cardio", "level": "beginner"},
            ]
        ),
        encoding="utf-8",
    )
    settings.EXERCISES_SOURCE = str(source)

    catalog.import_all()

    assert [e.slug for e in Exercise.objects.all()] == ["Valide"]


@pytest.mark.empty_catalog
def test_une_source_vide_est_consideree_comme_chargee(settings, tmp_path):
    """Sans exercice à charger, l'amorçage n'a aucune raison de retenir l'utilisateur."""
    source = tmp_path / "vide.json"
    source.write_text("[]", encoding="utf-8")
    settings.EXERCISES_SOURCE = str(source)

    assert catalog.progress().percent == 100
    assert catalog.is_loaded() is True


def test_les_objets_se_nomment_lisiblement():
    assert str(Exercise.objects.get(slug="Barbell_Squat")) == "Barbell Squat"
    assert str(Muscle.objects.get(slug="chest")) == "Pectoraux"


@pytest.mark.empty_catalog
def test_une_valeur_hors_referentiel_est_ecartee(settings, tmp_path):
    """Un niveau inventé ne doit pas entrer en base sous prétexte qu'il est dans la source."""
    source = tmp_path / "exotique.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "Mystere",
                    "name": "Mystère",
                    "category": "strength",
                    "level": "beginner",
                    "equipment": "jetpack",
                    "force": "twist",
                }
            ]
        ),
        encoding="utf-8",
    )
    settings.EXERCISES_SOURCE = str(source)

    catalog.import_all()

    mystere = Exercise.objects.get(slug="Mystere")
    assert mystere.equipment == ""
    assert mystere.force == ""


# --------------------------------------------------------------------------- #
# Illustrations vendorées (issue #29)
# --------------------------------------------------------------------------- #


def test_les_illustrations_sont_copiees_vers_le_media(settings, tmp_path):
    source = tmp_path / "source_images"
    (source / "Barbell_Squat").mkdir(parents=True)
    (source / "Barbell_Squat" / "0.jpg").write_bytes(b"jpeg-content")
    settings.EXERCISES_IMAGES_SOURCE = str(source)
    settings.MEDIA_ROOT = str(tmp_path / "media")

    catalog.sync_images(["Barbell_Squat/0.jpg"])

    copie = tmp_path / "media" / "exercises" / "Barbell_Squat" / "0.jpg"
    assert copie.read_bytes() == b"jpeg-content"


def test_une_illustration_deja_copiee_n_est_pas_relue(settings, tmp_path):
    source = tmp_path / "source_images"
    (source / "Barbell_Squat").mkdir(parents=True)
    (source / "Barbell_Squat" / "0.jpg").write_bytes(b"version-recente")
    settings.EXERCISES_IMAGES_SOURCE = str(source)
    settings.MEDIA_ROOT = str(tmp_path / "media")

    destination = tmp_path / "media" / "exercises" / "Barbell_Squat"
    destination.mkdir(parents=True)
    (destination / "0.jpg").write_bytes(b"version-en-place")

    catalog.sync_images(["Barbell_Squat/0.jpg"])

    assert (destination / "0.jpg").read_bytes() == b"version-en-place"


def test_une_illustration_absente_de_la_source_est_ignoree(settings, tmp_path):
    """Les illustrations sont un supplément : leur absence ne doit rien casser."""
    settings.EXERCISES_IMAGES_SOURCE = str(tmp_path / "introuvable")
    settings.MEDIA_ROOT = str(tmp_path / "media")

    catalog.sync_images(["Inconnu/0.jpg"])

    assert not (tmp_path / "media" / "exercises" / "Inconnu").exists()


def test_import_batch_synchronise_les_illustrations_du_lot(settings, tmp_path):
    source = tmp_path / "source_images"
    (source / "Barbell_Squat").mkdir(parents=True)
    (source / "Barbell_Squat" / "0.jpg").write_bytes(b"jpeg-content")
    settings.EXERCISES_IMAGES_SOURCE = str(source)
    settings.MEDIA_ROOT = str(tmp_path / "media")

    catalog.import_all()

    copie = tmp_path / "media" / "exercises" / "Barbell_Squat" / "0.jpg"
    assert copie.exists()


def _source_illustrations(tmp_path, settings) -> None:
    """Source vendorée des deux illustrations du squat, média vide."""
    source = tmp_path / "source_images" / "Barbell_Squat"
    source.mkdir(parents=True)
    (source / "0.jpg").write_bytes(b"face")
    (source / "1.jpg").write_bytes(b"profil")
    settings.EXERCISES_IMAGES_SOURCE = str(tmp_path / "source_images")
    settings.MEDIA_ROOT = str(tmp_path / "media")


def test_sync_all_images_recopie_les_illustrations_d_un_catalogue_deja_charge(settings, tmp_path):
    """Base reprise, volume média neuf : les illustrations reviennent (issue #182)."""
    _source_illustrations(tmp_path, settings)

    copied = catalog.sync_all_images()

    media = tmp_path / "media" / "exercises" / "Barbell_Squat"
    assert copied == 2
    assert (media / "0.jpg").read_bytes() == b"face"
    assert (media / "1.jpg").read_bytes() == b"profil"


def test_sync_all_images_ne_copie_que_les_fichiers_absents(settings, tmp_path):
    _source_illustrations(tmp_path, settings)
    media = tmp_path / "media" / "exercises" / "Barbell_Squat"
    media.mkdir(parents=True)
    (media / "0.jpg").write_bytes(b"deja-la")

    copied = catalog.sync_all_images()

    assert copied == 1
    assert (media / "0.jpg").read_bytes() == b"deja-la"
    assert catalog.sync_all_images() == 0


def test_sync_all_images_n_ecrit_rien_en_base(settings, tmp_path, django_assert_num_queries):
    _source_illustrations(tmp_path, settings)

    with django_assert_num_queries(1):
        catalog.sync_all_images()


@pytest.mark.empty_catalog
def test_sync_all_images_sans_catalogue_ne_fait_rien(settings, tmp_path):
    """Installation neuve : rien à copier, l'écran de chargement s'en chargera."""
    _source_illustrations(tmp_path, settings)

    assert catalog.sync_all_images() == 0
    assert not (tmp_path / "media").exists()


def test_les_adresses_d_illustration_pointent_vers_le_media(settings):
    settings.MEDIA_URL = "/media/"

    squat = Exercise.objects.get(slug="Barbell_Squat")

    assert squat.image_urls == [
        "/media/exercises/Barbell_Squat/0.jpg",
        "/media/exercises/Barbell_Squat/1.jpg",
    ]


# --------------------------------------------------------------------------- #
# Traduction à la demande (issue #29)
# --------------------------------------------------------------------------- #


def stub_translation(monkeypatch, translated):
    monkeypatch.setattr(
        catalog.translation, "translate_instructions", lambda instructions: translated
    )


def test_sans_loption_traduire_les_consignes_restent_en_anglais(monkeypatch):
    def refuser(instructions):
        raise AssertionError("la traduction ne doit pas être demandée sans l'option")

    monkeypatch.setattr(catalog.translation, "translate_instructions", refuser)

    catalog.import_all()

    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == []


def test_loption_traduire_enregistre_la_traduction(monkeypatch):
    traduit = ["Traduit un.", "Traduit deux.", "Traduit trois."]
    stub_translation(monkeypatch, traduit)

    catalog.import_all(translate=True)

    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == traduit


def test_une_fiche_deja_traduite_n_est_pas_retraduite(monkeypatch):
    squat = Exercise.objects.get(slug="Barbell_Squat")
    squat.instructions_fr = ["Déjà traduit."]
    squat.save()

    demandes = []
    monkeypatch.setattr(
        catalog.translation,
        "translate_instructions",
        lambda instructions: demandes.append(instructions) or ["Traduit."],
    )

    catalog.import_all(translate=True)

    assert squat.instructions not in demandes
    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == ["Déjà traduit."]


def test_un_echec_de_traduction_laisse_la_fiche_en_anglais(monkeypatch):
    stub_translation(monkeypatch, None)

    catalog.import_all(translate=True)

    assert Exercise.objects.get(slug="Barbell_Squat").instructions_fr == []


def test_une_fiche_sans_consigne_n_est_pas_envoyee_en_traduction(monkeypatch):
    demandes = []
    monkeypatch.setattr(
        catalog.translation,
        "translate_instructions",
        lambda instructions: demandes.append(instructions) or ["Traduit."],
    )

    catalog.import_all(translate=True)

    assert [] not in demandes


# --------------------------------------------------------------------------- #
# Régions du corps pour l'iconographie corporelle (issue #108)
# --------------------------------------------------------------------------- #


def _muscle(slug: str, name: str) -> Muscle:
    """Le catalogue de test précharge déjà certains muscles : `get_or_create`
    évite une collision d'unicité sur leur slug."""
    muscle, _ = Muscle.objects.get_or_create(slug=slug, defaults={"name": name})
    return muscle


def test_body_regions_reduit_au_seul_libelle_des_regions():
    dos = _muscle("lats", "Dorsaux")
    jambes = _muscle("quadriceps", "Quadriceps")

    assert catalog.body_regions([dos, jambes]) == ["Dos", "Bas du corps"]


def test_body_regions_respecte_l_ordre_des_regions():
    """L'ordre suit `MUSCLE_REGIONS`, pas celui des muscles fournis en entrée."""
    jambes = _muscle("calves", "Mollets")
    haut = _muscle("biceps", "Biceps")

    assert catalog.body_regions([jambes, haut]) == ["Haut du corps", "Bas du corps"]


def test_body_regions_ecarte_un_muscle_non_mappe():
    """Un muscle hors `MUSCLE_REGIONS` rejoint « Autres », sans zone dédiée :
    mieux vaut n'éclairer aucune région qu'un rapprochement hasardeux."""
    inconnu = _muscle("inclassable", "Inclassable")

    assert catalog.body_regions([inconnu]) == []


def test_body_regions_vide_sans_muscle():
    assert catalog.body_regions([]) == []
    assert Exercise.objects.get(slug="Text_Only_Exercise").instructions_fr == []


# --------------------------------------------------------------------------- #
# Corde à sauter (issue #117)
# --------------------------------------------------------------------------- #


def test_une_correction_de_materiel_prime_sur_la_source(monkeypatch):
    monkeypatch.setitem(catalog.EQUIPMENT_OVERRIDES, "Barbell_Squat", "jump rope")

    catalog.import_all()

    assert Exercise.objects.get(slug="Barbell_Squat").equipment == Exercise.Equipment.JUMP_ROPE


def test_le_catalogue_livre_classe_la_corde_a_sauter():
    """Garde-fou : la fiche existe toujours dans la source et reste reclassée."""
    source = json.loads((catalog.settings.BASE_DIR / "src" / "exercises.json").read_text("utf-8"))
    slugs = {entry["id"] for entry in source}

    assert set(catalog.EQUIPMENT_OVERRIDES) <= slugs
    assert catalog.EQUIPMENT_OVERRIDES["Rope_Jumping"] in Exercise.Equipment.values


# --------------------------------------------------------------------------- #
# Pliométriques de type circuit reclassées en cardio (issue #200)
# --------------------------------------------------------------------------- #


def _livre() -> dict[str, dict]:
    source = json.loads((catalog.settings.BASE_DIR / "src" / "exercises.json").read_text("utf-8"))
    return {entry["id"]: entry for entry in source}


def test_un_reclassement_en_cardio_prime_sur_la_source(monkeypatch):
    monkeypatch.setattr(catalog, "CARDIO_OVERRIDES", frozenset({"Barbell_Squat"}))

    catalog.import_all()

    assert Exercise.objects.get(slug="Barbell_Squat").category == Exercise.Category.CARDIO
    assert Exercise.objects.get(slug="Calf_Stretch").category == Exercise.Category.STRETCHING


def test_chaque_fiche_reclassee_est_une_pliometrie_au_poids_du_corps_du_catalogue_livre():
    """Garde-fou : un identifiant mal recopié ne reclasserait rien, silencieusement."""
    livre = _livre()

    assert not catalog.CARDIO_OVERRIDES - livre.keys()
    for slug in catalog.CARDIO_OVERRIDES:
        assert livre[slug]["category"] == "plyometrics"
        assert livre[slug]["equipment"] in (None, "body only")


def test_la_migration_reprend_la_liste_du_catalogue():
    migration = importlib.import_module("exercises.migrations.0007_pliometrie_en_cardio")

    assert set(migration.SLUGS) == catalog.CARDIO_OVERRIDES


def test_la_migration_reclasse_une_base_deja_chargee():
    from django.apps import apps

    migration = importlib.import_module("exercises.migrations.0007_pliometrie_en_cardio")
    Exercise.objects.create(
        slug="Star_Jump", name="Star Jump", category="plyometrics", level="beginner"
    )
    Exercise.objects.create(
        slug="Split_Jump", name="Split Jump", category="plyometrics", level="beginner"
    )

    migration.classer_en_cardio(apps, None)

    assert Exercise.objects.get(slug="Star_Jump").category == Exercise.Category.CARDIO
    assert Exercise.objects.get(slug="Split_Jump").category == Exercise.Category.PLYOMETRICS

    migration.rendre_a_la_pliometrie(apps, None)

    assert Exercise.objects.get(slug="Star_Jump").category == Exercise.Category.PLYOMETRICS
