"""Sonde de santé du conteneur (issue #174) : interroge /healthz en local.

Bibliothèque standard seulement — l'image n'embarque ni curl ni wget.
`Host: localhost`, toujours accepté par `ALLOWED_HOSTS` (config.settings.base),
quelles que soient les adresses publiques configurées.
"""

import os
import sys
import urllib.request

port = os.environ.get("DJANGO_PORT", "5907")
request = urllib.request.Request(f"http://127.0.0.1:{port}/healthz", headers={"Host": "localhost"})

try:
    with urllib.request.urlopen(request, timeout=4) as response:  # noqa: S310
        sys.exit(0 if response.status == 200 else 1)
# Toute erreur, quelle qu'elle soit, rend le conteneur « unhealthy ».
except Exception as exc:
    print(f"Sonde de santé en échec : {exc}", file=sys.stderr)
    sys.exit(1)
