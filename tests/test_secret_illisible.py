"""Secret chiffré avec une ancienne clé (issue #173).

Quand CREDENTIALS_ENCRYPTION_KEY change, la lecture d'un secret ne doit plus
faire tomber les écrans qui le chargent — à commencer par celui qui permet de
le ressaisir — et la valeur chiffrée doit rester intacte en base tant qu'un
nouveau secret n'est pas saisi.
"""

import pytest
from cryptography.fernet import Fernet
from django.db import connection
from django.urls import reverse

from aiproviders import fields
from aiproviders.clients import get_active_client
from aiproviders.models import ProviderCredential
from homeassistant.client import get_client
from homeassistant.models import Connection, Entity
from workouts.models import Workout

pytestmark = pytest.mark.django_db

ALERTE = "ne se déchiffre plus"


@pytest.fixture
def changer_de_cle(settings):
    """Remplace CREDENTIALS_ENCRYPTION_KEY ; renvoie de quoi restaurer l'ancienne."""
    ancienne = settings.CREDENTIALS_ENCRYPTION_KEY

    def changer() -> None:
        settings.CREDENTIALS_ENCRYPTION_KEY = Fernet.generate_key().decode()
        fields._fernet.cache_clear()

    def restaurer() -> None:
        settings.CREDENTIALS_ENCRYPTION_KEY = ancienne
        fields._fernet.cache_clear()

    yield changer, restaurer
    restaurer()


def _chiffre_en_base(table: str, colonne: str, pk: int) -> str:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {colonne} FROM {table} WHERE id = %s", [pk])  # noqa: S608
        return cursor.fetchone()[0]


@pytest.fixture
def credential_illisible(changer_de_cle):
    changer, _restaurer = changer_de_cle
    credential = ProviderCredential.objects.create(provider="gemini", secret="cle-gemini")
    changer()
    return credential


@pytest.fixture
def connexion_illisible(changer_de_cle):
    changer, _restaurer = changer_de_cle
    ha = Connection.objects.create(base_url="http://ha.test:8123/", token="jeton-ha")
    changer()
    return ha


def _formset_vide() -> dict:
    return {
        "form-TOTAL_FORMS": "0",
        "form-INITIAL_FORMS": "0",
        "form-MIN_NUM_FORMS": "0",
        "form-MAX_NUM_FORMS": "5",
    }


# --------------------------------------------------------------------------- #
# Lecture et écriture du champ
# --------------------------------------------------------------------------- #


def test_un_secret_illisible_se_lit_comme_absent(credential_illisible):
    credential = ProviderCredential.objects.get(pk=credential_illisible.pk)

    assert credential.secret == ""
    assert not credential.secret
    assert credential.secret_unreadable is True
    assert credential.is_configured is False
    assert credential.masked_secret == ""


def test_un_secret_lisible_n_est_pas_signale(changer_de_cle):
    credential = ProviderCredential.objects.create(provider="gemini", secret="cle-gemini")

    assert ProviderCredential.objects.get(pk=credential.pk).secret_unreadable is False


def test_reenregistrer_sans_nouveau_secret_preserve_le_chiffre(changer_de_cle):
    changer, restaurer = changer_de_cle
    credential = ProviderCredential.objects.create(provider="gemini", secret="cle-gemini")
    table = "aiproviders_providercredential"
    avant = _chiffre_en_base(table, "secret", credential.pk)

    changer()
    relu = ProviderCredential.objects.get(pk=credential.pk)
    relu.default_model = "gemini-2.5-flash"
    relu.save()

    assert _chiffre_en_base(table, "secret", credential.pk) == avant
    restaurer()
    assert ProviderCredential.objects.get(pk=credential.pk).secret == "cle-gemini"


def test_la_lecture_illisible_est_journalisee(credential_illisible, caplog):
    with caplog.at_level("WARNING", logger="aiproviders.fields"):
        ProviderCredential.objects.get(pk=credential_illisible.pk)

    assert "CREDENTIALS_ENCRYPTION_KEY" in caplog.text
    assert "aiproviders.ProviderCredential" in caplog.text


# --------------------------------------------------------------------------- #
# Fournisseurs IA
# --------------------------------------------------------------------------- #


def test_aucun_fournisseur_actif_quand_la_cle_est_illisible(credential_illisible):
    assert get_active_client() is None


def test_l_ecran_d_une_seance_reste_accessible(credential_illisible, logged_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.CIRCUIT, duration_minutes=20)

    response = logged_client.get(reverse("workouts:detail", args=[workout.pk]))

    assert response.status_code == 200


def test_la_liste_des_fournisseurs_signale_la_cle_illisible(credential_illisible, staff_client):
    response = staff_client.get(reverse("aiproviders:list"))

    assert response.status_code == 200
    assert "Clé illisible" in response.content.decode()


def test_le_formulaire_explique_et_exige_une_nouvelle_cle(credential_illisible, staff_client):
    url = reverse("aiproviders:edit", args=["gemini"])

    page = staff_client.get(url)
    refus = staff_client.post(url, {"secret": "", "default_model": "", "is_active": "on"})

    assert page.status_code == 200
    assert ALERTE in page.content.decode()
    assert refus.status_code == 200
    assert ProviderCredential.objects.get(pk=credential_illisible.pk).secret_unreadable


def test_ressaisir_la_cle_la_rend_de_nouveau_lisible(credential_illisible, staff_client):
    url = reverse("aiproviders:edit", args=["gemini"])

    response = staff_client.post(
        url, {"secret": "nouvelle-cle", "default_model": "", "is_active": "on"}
    )

    assert response.status_code == 302
    relu = ProviderCredential.objects.get(pk=credential_illisible.pk)
    assert relu.secret == "nouvelle-cle"
    assert relu.is_configured is True


# --------------------------------------------------------------------------- #
# Home Assistant
# --------------------------------------------------------------------------- #


def test_la_configuration_home_assistant_reste_accessible(connexion_illisible, staff_client):
    response = staff_client.get(reverse("homeassistant:settings"))

    assert response.status_code == 200
    assert ALERTE in response.content.decode()


def test_le_jeton_illisible_doit_etre_ressaisi(connexion_illisible, staff_client):
    payload = {"base_url": "http://ha.test:8123/", "token": "", **_formset_vide()}

    response = staff_client.post(reverse("homeassistant:settings"), payload)

    assert response.status_code == 200
    assert Connection.load().token_unreadable is True


def test_ressaisir_le_jeton_le_rend_de_nouveau_lisible(connexion_illisible, staff_client):
    payload = {"base_url": "http://ha.test:8123/", "token": "nouveau-jeton", **_formset_vide()}

    response = staff_client.post(reverse("homeassistant:settings"), payload)

    assert response.status_code == 302
    assert Connection.load().token == "nouveau-jeton"
    page = staff_client.get(reverse("homeassistant:settings")).content.decode()
    assert ALERTE not in page


def test_une_carte_d_entite_ne_tombe_pas_en_erreur(connexion_illisible, logged_client):
    entity = Entity.objects.create(entity_id="switch.ventilateur", label="Ventilateur")

    response = logged_client.get(reverse("homeassistant:entity", args=[entity.pk]))

    assert get_client() is None
    assert response.status_code == 200
    assert "pas configuré" in response.content.decode()


# --------------------------------------------------------------------------- #
# Clé de chiffrement absente ou invalide (issue #188)
# --------------------------------------------------------------------------- #


@pytest.fixture(params=["", "pas-une-cle-fernet"], ids=["absente", "invalide"])
def cle_inutilisable(request, settings):
    """Un fournisseur et une connexion en base, puis une clé absente ou invalide."""
    ProviderCredential.objects.create(provider="gemini", secret="cle-gemini")
    Connection.objects.create(base_url="http://ha.test:8123/", token="jeton-ha")
    entity = Entity.objects.create(
        entity_id="switch.ventilateur",
        label="Ventilateur",
        show_on_workout=True,
        show_in_timer=True,
    )
    ancienne = settings.CREDENTIALS_ENCRYPTION_KEY
    settings.CREDENTIALS_ENCRYPTION_KEY = request.param
    fields._fernet.cache_clear()
    yield entity
    settings.CREDENTIALS_ENCRYPTION_KEY = ancienne
    fields._fernet.cache_clear()


def test_sans_cle_aucun_fournisseur_actif(cle_inutilisable, caplog):
    assert get_active_client() is None
    assert "CREDENTIALS_ENCRYPTION_KEY" in caplog.text


def test_sans_cle_l_ecran_d_une_seance_reste_accessible(cle_inutilisable, logged_client, user):
    workout = Workout.objects.create(user=user, format=Workout.Format.CIRCUIT, duration_minutes=20)

    response = logged_client.get(reverse("workouts:detail", args=[workout.pk]))

    assert response.status_code == 200


def test_sans_cle_le_catalogue_reste_accessible(cle_inutilisable, logged_client):
    assert logged_client.get(reverse("exercises:list")).status_code == 200


def test_sans_cle_une_carte_d_entite_porte_son_erreur(cle_inutilisable, logged_client):
    response = logged_client.get(reverse("homeassistant:entity", args=[cle_inutilisable.pk]))

    assert response.status_code == 200
    assert "CREDENTIALS_ENCRYPTION_KEY" in response.content.decode()


def test_sans_cle_la_configuration_garde_sa_page_dediee(cle_inutilisable, staff_client):
    """Le personnel doit toujours apprendre que la clé manque, pas un « non configuré »."""
    response = staff_client.get(reverse("aiproviders:list"))

    assert response.status_code == 503
