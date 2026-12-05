#!/bin/sh
# Point d'entrée du conteneur (issue #174) : migrations, puis Gunicorn.
#
# Les migrations passent à chaque démarrage : un déploiement d'une nouvelle
# image suffit, sans commande à lancer à la main. Elles s'exécutent avant que
# Gunicorn n'ouvre le port — la sonde de santé ne passe au vert qu'ensuite.
set -eu

mkdir -p "$(dirname "${DJANGO_DB_PATH}")" "${DJANGO_MEDIA_ROOT}"

python manage.py migrate --noinput

# Illustrations du catalogue absentes du volume média (issue #182) : une base
# reprise arrive avec ses exercices, jamais réimportés. Seuls les fichiers
# manquants sont copiés, rien n'est écrit en base. load_exercises n'est pas
# appelée ici : une installation neuve passe par l'écran de chargement.
python manage.py sync_exercise_images

# --timeout 200 : un appel à Claude Gateway peut durer jusqu'à 180 s
# (docs/INSTALL.md, « Fournisseurs d'IA ») ; au défaut de 30 s, le worker
# serait tué en pleine génération.
exec gunicorn config.wsgi \
    --bind "0.0.0.0:${DJANGO_PORT}" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --timeout "${GUNICORN_TIMEOUT:-200}" \
    --access-logfile - \
    --error-logfile -
