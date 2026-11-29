"""Champ de modèle chiffré au repos.

Les clés d'API des fournisseurs d'IA sont chiffrées avec Fernet avant d'atteindre
la base : une copie du dump SQL ne suffit pas à les exploiter. La clé de
chiffrement vit dans l'environnement (`CREDENTIALS_ENCRYPTION_KEY`), jamais en base.

Conséquence assumée : le contenu chiffré n'est pas déterministe, on ne peut donc
ni filtrer ni indexer sur ce champ. Ce n'est pas une limite gênante pour un secret.
"""

import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

logger = logging.getLogger(__name__)


class EncryptionKeyError(ImproperlyConfigured):
    """CREDENTIALS_ENCRYPTION_KEY absente ou invalide : credentials illisibles.

    Distincte d'`ImproperlyConfigured` pour que les vues puissent l'attraper
    spécifiquement et afficher un message actionnable, plutôt que de laisser
    remonter une page d'erreur technique jusqu'au personnel qui configure un
    fournisseur IA.
    """


_GENERATE_KEY_HINT = (
    'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
)


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = settings.CREDENTIALS_ENCRYPTION_KEY
    if not key:
        raise EncryptionKeyError(
            "CREDENTIALS_ENCRYPTION_KEY n'est pas renseignée : impossible de lire ou "
            f"d'écrire un credential IA. En générer une : {_GENERATE_KEY_HINT}"
        )
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise EncryptionKeyError(
            "CREDENTIALS_ENCRYPTION_KEY n'est pas une clé Fernet valide. "
            f"En générer une : {_GENERATE_KEY_HINT}"
        ) from exc


class UnreadableSecret(str):
    """Secret chiffré avec une autre clé que `CREDENTIALS_ENCRYPTION_KEY` (issue #173).

    Se lit comme une chaîne vide — le fournisseur ou la connexion passe pour
    « non configuré », aucun écran ne tombe en erreur — mais garde le texte
    chiffré d'origine : réenregistrer la ligne sans saisir de nouveau secret le
    réécrit tel quel, si bien que restaurer l'ancienne clé le rend de nouveau
    lisible. Lever une exception dès la lecture rendait au contraire
    inaccessible jusqu'à l'écran qui permet de ressaisir le secret.
    """

    ciphertext: str

    def __new__(cls, ciphertext: str) -> "UnreadableSecret":
        instance = super().__new__(cls, "")
        instance.ciphertext = ciphertext
        return instance


def is_unreadable(value: object) -> bool:
    """Vrai si `value` est un secret en base que la clé courante ne déchiffre pas."""
    return isinstance(value, UnreadableSecret)


class EncryptedTextField(models.TextField):
    """TextField dont la valeur est chiffrée en base et déchiffrée à la lecture."""

    def get_prep_value(self, value: str | None) -> str | None:
        if isinstance(value, UnreadableSecret):
            return value.ciphertext
        if value in (None, ""):
            return value
        return _fernet().encrypt(str(value).encode()).decode()

    def from_db_value(self, value, expression, connection) -> str | None:
        if value in (None, ""):
            return value
        try:
            return _fernet().decrypt(value.encode()).decode()
        except InvalidToken:
            logger.warning(
                "Secret illisible dans %s : CREDENTIALS_ENCRYPTION_KEY a changé depuis "
                "son enregistrement. Restaurer l'ancienne clé ou ressaisir le secret.",
                self.model._meta.label,
            )
            return UnreadableSecret(value)
