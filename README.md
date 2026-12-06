# Ultimate Gym Generator

Générateur de programmes d'entraînement assisté par IA. Application Django
servie sur le port **5907** (« sport » en leet).

À ce stade, les fondations sont posées — configuration, base de données,
authentification, credentials IA, catalogue d'exercices, socle visuel et
minuteur de suivi de séance. La génération de programmes n'est pas encore
implémentée.

## Pile technique

| Rôle | Choix |
|---|---|
| Runtime | Python 3.13+ · Django 6.1 |
| Base | SQLite, fichier local (`DJANGO_DB_PATH`) |
| Interface | Gabarits Django + HTMX 2 (vendoré) + Tailwind CSS 4 (CLI autonome, zéro Node) |
| Fournisseurs IA | Claude Gateway (passerelle Claude Code du réseau local) et Gemini, en REST via httpx |
| Comptes | Mono-utilisateur par défaut, multi-utilisateurs pris en charge ; SSO OpenID Connect facultatif |
| Serveur | Gunicorn + WhiteNoise, en conteneur Docker (Komodo) |

## Déploiement

En production, l'application tourne en conteneur : image publiée sur
`ghcr.io/lenoirpatrick/ultimate_gym_generator` (amd64, arm64) et `compose.yaml`
prêt pour une *Stack* Komodo — voir [`docs/INSTALL.md`, § 8](docs/INSTALL.md#8-déploiement-en-conteneur-komodo).

## Démarrage rapide

Prérequis : Python 3.13+ et le CLI autonome de Tailwind CSS (zéro Node,
installation détaillée dans [`docs/INSTALL.md`](docs/INSTALL.md#3-installation-locale)).

```bash
pip install -r requirements.txt

cp .env.example .env
# Renseigner au minimum : DJANGO_SECRET_KEY, CREDENTIALS_ENCRYPTION_KEY.

make css
python manage.py migrate
python manage.py createsuperuser
```

L'application écoute sur <http://localhost:5907>.

- Installation détaillée, variables de configuration : [`docs/INSTALL.md`](docs/INSTALL.md)

## Commandes de développement

```bash
make install      # dépendances de développement
make css          # compile assets/css → core/static/core/css/app.css
make run          # serveur de développement sur le port 5907
make migrate      # applique les migrations
make superuser    # crée un compte administrateur
make exercises    # charge le catalogue d'exercices (idempotent)
make test         # pytest + couverture
make lint         # ruff check + ruff format --check
```

`make help` liste les cibles disponibles.

## Contribuer

Conventions de code, règles graphiques et posture attendue : voir
[`CLAUDE.md`](CLAUDE.md) — document vivant tenu à jour à chaque décision
visuelle ou technique.

## Licences

Le catalogue d'exercices vendoré (`src/exercises.json` et ses illustrations)
provient de [free-exercise-db](https://github.com/yuhonas/free-exercise-db)
(licence Unlicense).
Chaque fiche enregistre sa source et sa licence ; celles dont la licence
exige une mention (Creative Commons BY ou BY-SA) l'affichent en pied de fiche.
