# syntax=docker/dockerfile:1
#
# Image de l'application (issue #174) — voir docs/INSTALL.md, « Déploiement en
# conteneur ». Deux étapes :
#   1. css     : compile la feuille Tailwind avec le CLI autonome (zéro Node) ;
#   2. runtime : Python, dépendances, code, feuille compilée et statiques
#                publiés. Rien d'autre que /data ne change à l'exécution.

ARG PYTHON_VERSION=3.13

# --------------------------------------------------------------------------- #
# 1. Feuille de style
# --------------------------------------------------------------------------- #
FROM python:${PYTHON_VERSION}-slim AS css

# Version épinglée : une feuille identique d'une construction à l'autre.
ARG TAILWIND_VERSION=v4.3.5
# Posée par BuildKit selon la plateforme visée (amd64, arm64).
ARG TARGETARCH

WORKDIR /src

RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
        amd64) asset=tailwindcss-linux-x64 ;; \
        arm64) asset=tailwindcss-linux-arm64 ;; \
        *) echo "Architecture non prise en charge par Tailwind : ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/usr/local/bin/tailwindcss')" \
        "https://github.com/tailwindlabs/tailwindcss/releases/download/${TAILWIND_VERSION}/${asset}"; \
    chmod +x /usr/local/bin/tailwindcss

# Seulement ce que Tailwind lit : ses feuilles et les gabarits d'où il tire
# les classes utilitaires (voir assets/css/input.css).
COPY assets ./assets
COPY accounts ./accounts
COPY aiproviders ./aiproviders
COPY core ./core
COPY exercises ./exercises
COPY homeassistant ./homeassistant
COPY workouts ./workouts

RUN tailwindcss -i assets/css/input.css -o core/static/core/css/app.css --minify

# --------------------------------------------------------------------------- #
# 2. Exécution
# --------------------------------------------------------------------------- #
FROM python:${PYTHON_VERSION}-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Tout ce qui doit survivre au conteneur vit dans le volume /data.
    DJANGO_DB_PATH=/data/db.sqlite3 \
    DJANGO_MEDIA_ROOT=/data/media \
    DJANGO_PORT=5907

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY . .
COPY --from=css /src/core/static/core/css/app.css core/static/core/css/app.css

# `touch` : la feuille doit rester plus récente que ses sources pour le
# garde-fou de démarrage (issue #171). Clés factices le temps de
# `collectstatic` seulement — jamais présentes dans l'image finale.
RUN touch core/static/core/css/app.css \
    && DJANGO_SECRET_KEY=construction-seulement CREDENTIALS_ENCRYPTION_KEY= \
       python manage.py collectstatic --noinput \
    && chmod +x docker/entrypoint.sh

# Utilisateur non-root, uid 1000 : celui d'un compte `pi` ou du premier compte
# d'un Linux courant, propriétaire d'un dossier de données monté depuis l'hôte.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin ugg \
    && mkdir -p /data/media \
    && chown -R ugg:ugg /data
USER ugg

VOLUME ["/data"]
EXPOSE 5907

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "docker/healthcheck.py"]

ENTRYPOINT ["docker/entrypoint.sh"]
