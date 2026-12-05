"""Fabrique d'adaptateurs de fournisseurs d'IA."""

import logging

from .base import BaseClient, PingResult, ProviderError
from .claude_gateway import ClaudeGatewayClient
from .gemini import GeminiClient

logger = logging.getLogger(__name__)

_CLIENTS: dict[str, type[BaseClient]] = {
    "claude_gateway": ClaudeGatewayClient,
    "gemini": GeminiClient,
}


def get_client(credential) -> BaseClient:
    """Retourne l'adaptateur correspondant à un `ProviderCredential`."""
    try:
        return _CLIENTS[credential.provider](credential)
    except KeyError as exc:
        raise ProviderError(f"Fournisseur « {credential.provider} » non supporté.") from exc


def get_active_client() -> BaseClient | None:
    """Adaptateur du premier fournisseur utilisable, ou `None` s'il n'y en a aucun.

    L'installation peut fonctionner sans aucun fournisseur : tout appel d'IA est
    un supplément, jamais une dépendance. L'ordre est celui du registre, faute
    d'une préférence explicite — il n'y en a pas besoin tant qu'on ne configure
    qu'un fournisseur à la fois.
    """
    from aiproviders.fields import EncryptionKeyError
    from aiproviders.models import ProviderCredential
    from aiproviders.registry import PROVIDERS

    # Clé de chiffrement absente ou invalide (issue #188) : même lecture qu'un
    # secret chiffré avec une autre clé (#173) — aucun fournisseur, plutôt
    # qu'une erreur sur l'écran d'une séance ou du catalogue. Les écrans de
    # configuration, eux, lisent les credentials directement et gardent leur
    # page dédiée.
    try:
        configured = {
            credential.provider: credential
            for credential in ProviderCredential.objects.filter(is_active=True)
            if credential.is_configured
        }
    except EncryptionKeyError as exc:
        logger.warning("Fournisseur IA ignoré : %s", exc)
        return None

    for spec in PROVIDERS:
        credential = configured.get(spec.slug)
        if credential is not None:
            return get_client(credential)

    return None


__all__ = ["BaseClient", "PingResult", "ProviderError", "get_active_client", "get_client"]
