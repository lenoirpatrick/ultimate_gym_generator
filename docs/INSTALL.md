# Installation

Deux façons de faire tourner l'application :

- **en conteneur** (recommandé en production) — image Docker déployée comme
  *Stack* Komodo, voir [§ 8](#8-déploiement-en-conteneur-komodo) ;
- **installation locale** (§ 3) — pour développer, ou sans Docker.

L'application écoute sur le port **5907** (« sport » en leet).

---

## 1. Variables de configuration

Toute la configuration passe par l'environnement. Partir de `.env.example`,
qui documente chaque variable.

### Obligatoires

| Variable | Rôle |
|---|---|
| `DJANGO_SECRET_KEY` | Signature des sessions et des jetons CSRF. `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `CREDENTIALS_ENCRYPTION_KEY` | Chiffre les clés d'API stockées en base. `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `DJANGO_ALLOWED_HOSTS` | Noms d'hôte servis. Obligatoire en production. |

> ⚠️ **`CREDENTIALS_ENCRYPTION_KEY` est à sauvegarder hors de la base.** La
> perdre rend illisibles tous les credentials IA déjà enregistrés : il faudra
> les ressaisir. La changer produit le même effet.

### Principales variables facultatives

| Variable | Défaut | Rôle |
|---|---|---|
| `DJANGO_DEBUG` | `False` | `True` en développement uniquement |
| `DJANGO_PORT` | `5907` | Port d'écoute |
| `DJANGO_ADMIN_URL` | `admin/` | Déplaçable pour réduire la surface d'attaque |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | vide | Requis derrière un reverse proxy HTTPS |
| `DJANGO_TIME_ZONE` | `Europe/Paris` | |
| `DJANGO_DB_PATH` | fichier du projet | Chemin de la base SQLite ; à définir seulement pour la déplacer (voir § 2) |
| `DJANGO_STYLESHEET_CHECK` | `True` | Garde-fou sur la feuille de style (voir § 7) ; `False` seulement en dépannage |

---

## 2. Base de données

SQLite, uniquement — aucun serveur à installer ni à administrer.

Laisser `DJANGO_DB_PATH` vide dans `.env` : le fichier `db.sqlite3` est créé
à la racine du projet, qui reste en place d'un déploiement à l'autre
(`git pull` ne touche jamais un fichier non versionné). Ne renseigner la
variable que pour déplacer explicitement la base ailleurs sur le serveur.

---

## 3. Installation locale

Prérequis : Python 3.13 ou 3.14, et le CLI autonome de Tailwind CSS (aucun
Node requis) :

```bash
# Linux x64 — remplacer par arm64/armv7 sur Raspberry Pi (`uname -m` :
# aarch64 → arm64, armv7l → armv7), ou par macos-x64/macos-arm64 sur macOS.
curl -sLO https://github.com/tailwindlabs/tailwindcss/releases/latest/download/tailwindcss-linux-x64
chmod +x tailwindcss-linux-x64
sudo mv tailwindcss-linux-x64 /usr/local/bin/tailwindcss
tailwindcss --version
```

```bash
pip install -r requirements.txt

cp .env.example .env
# Générer DJANGO_SECRET_KEY et CREDENTIALS_ENCRYPTION_KEY.

make css                            # avant tout : voir « Garde-fou » au § 7
python manage.py migrate
python manage.py createsuperuser
python manage.py load_exercises     # catalogue d'exercices ; sinon chargé à la première ouverture
python manage.py runserver   # port 5907 par défaut, DJANGO_PORT sinon
```

Pendant le développement du CSS, `make css-watch` recompile à chaque
modification de gabarit.

### Vérifications

```bash
make test        # pytest + couverture
make lint        # ruff check + ruff format --check
make check       # python manage.py check --deploy
```

---

## 4. Après l'installation

### Premier compte

À la toute première ouverture, l'application redirige vers `/bienvenue/` : aucun
utilisateur n'existe encore, et cet écran crée le compte initial, qui reçoit les
droits d'administration. Il disparaît définitivement une fois le compte créé.

### Catalogue d'exercices

Le compte créé, l'application enchaîne sur `/exercices/chargement/` et importe
les 873 exercices livrés dans `src/exercises.json`. L'écran affiche l'avancement
et se referme définitivement une fois le catalogue en base.

Pour charger le catalogue sans passer par l'interface — déploiement automatisé,
installation sans navigateur — la commande est idempotente :

```bash
make exercises                                  # ou : python manage.py load_exercises
```

Ajouter `--force` pour réimporter un catalogue déjà chargé, après avoir
remplacé le fichier source. Celui-ci se déplace avec
`DJANGO_EXERCISES_SOURCE` si tu veux fournir ton propre référentiel ; les
illustrations vendorées suivent le même principe avec
`DJANGO_EXERCISES_IMAGES_SOURCE` (répertoire `<id>/0.jpg`, `<id>/1.jpg` par
exercice — voir `src/exercises/`).

Consignes en français et traduction unitaire : voir « Recharger le
référentiel » (Configuration → Admin, réservé au personnel) et le bouton
« Traduire cette fiche » sur une fiche non traduite — les deux dépendent d'un
fournisseur IA actif (`/settings/ai/`).

**Origine et licence.** Le catalogue (`src/exercises.json`) et ses
illustrations (`src/exercises/`) proviennent de
[`yuhonas/free-exercise-db`](https://github.com/yuhonas/free-exercise-db),
publié sous licence Unlicense (domaine public).
Chaque fiche enregistre sa source, sa licence, son auteur et l'adresse de la
fiche d'origine (`Exercise.source`, `license`, `license_url`,
`license_author`, `source_url`). Une entrée du catalogue qui ne les précise
pas est réputée venir de free-exercise-db, sous Unlicense. Une fiche dont la
licence exige une mention (tout sauf Unlicense et CC0) l'affiche en pied de
ses consignes, au catalogue comme dans le rappel en séance.

### Fournisseurs d'IA

1. Ouvrir **Fournisseurs IA** (`/settings/ai/`) — réservé aux administrateurs.
2. Enregistrer au moins un fournisseur : Claude Gateway (voir ci-dessous) ou
   Google Gemini, dont la fiche renvoie directement vers Google AI Studio pour
   créer la clé. Si les deux sont configurés, Claude Gateway est utilisé.
3. Utiliser **Tester la connexion** pour valider les credentials avant de
   compter dessus.

**Claude Gateway** est une passerelle HTTP installée sur le réseau local, qui
fait tourner Claude Code sans interface. Sa fiche demande l'adresse de la
passerelle (par exemple `http://192.168.1.10:8765`) et son jeton, la valeur de
`GATEWAY_TOKEN` dans `/etc/claude-gateway.env` sur la machine qui l'héberge.
Son API se consulte à cette adresse, suivie de `/docs`. Un appel peut durer
jusqu'à 180 s, et la passerelle n'en traite qu'un à la fois. Derrière
Gunicorn, relever le délai des workers en conséquence
(`gunicorn --timeout 200 …`) : avec la valeur par défaut de 30 s, le worker
serait tué en plein appel. L'image Docker le fait déjà (`GUNICORN_TIMEOUT`).

Les clés saisies sont chiffrées avant d'atteindre la base et ne sont jamais
réaffichées : seul un masque de la forme `••••••••f3a9` apparaît.

---

## 5. Comptes utilisateurs

L'installation est **mono-utilisateur par défaut**, et prend en charge autant de
comptes que nécessaire. Chaque compte porte un identifiant, un mot de passe, une
adresse e-mail, un avatar, un sexe, une taille et un poids ; les mesures sont
facultatives et alimenteront le calibrage des programmes. Toute donnée
d'entraînement se rattachera à un utilisateur.

| Écran | Chemin | Accès |
|---|---|---|
| Premier compte | `/bienvenue/` | Public, tant qu'aucun compte n'existe |
| Mon profil | `/profil/` | Utilisateur connecté |
| Mot de passe | `/profil/mot-de-passe/` | Utilisateur connecté |
| Liste des comptes | `/comptes/` | Administrateurs |
| Créer / modifier | `/comptes/nouveau/`, `/comptes/<id>/` | Administrateurs |

**Désactiver plutôt que supprimer.** Un compte désactivé ne peut plus se
connecter mais conserve son historique. Un administrateur ne peut ni se
désactiver ni se retirer ses propres droits : l'installation resterait sans
administrateur.

**Inscription libre.** Désactivée par défaut. `DJANGO_ALLOW_SELF_REGISTRATION=True`
ouvre `/inscription/` et affiche le lien sur la page de connexion. Les comptes
ainsi créés sont ordinaires, jamais administrateurs.

**Avatars.** Stockés dans `MEDIA_ROOT` (`media/` à la racine du projet par
défaut, ajustable via `DJANGO_MEDIA_ROOT`). Plafond par défaut : 2 Mo,
ajustable via `DJANGO_MAX_AVATAR_BYTES`. Django sert `/media/` lui-même, ce
qui convient à une installation auto-hébergée ; derrière un reverse proxy,
faire servir ce chemin directement par le proxy.

---

## 6. Connexion par SSO (OpenID Connect)

Facultatif et désactivé par défaut : tant que `OIDC_ENABLED` vaut `False`, aucune
route ni aucun bouton supplémentaire n'existe.

> ⚠️ **La connexion Google exige des identifiants OAuth.** Il n'existe pas de
> connexion « avec Gmail » sans clé : Google impose un *client ID* et un *client
> secret* créés dans Google Cloud Console pour toute application tierce. La
> procédure ci-dessous est le chemin le plus court pour y arriver.

### 6.1 Réglages communs

| Variable | Rôle |
|---|---|
| `OIDC_ENABLED` | Active l'intégration. Sans elle, tout le reste est ignoré. |
| `OIDC_PROVIDER_NAME` | Nom affiché sur le bouton (« Se connecter avec … ») |
| `OIDC_RP_CLIENT_ID` / `OIDC_RP_CLIENT_SECRET` | Identifiants délivrés par le fournisseur |
| `OIDC_OP_AUTHORIZATION_ENDPOINT` | URL d'autorisation |
| `OIDC_OP_TOKEN_ENDPOINT` | URL d'échange du jeton |
| `OIDC_OP_USER_ENDPOINT` | URL du profil (`userinfo`) |
| `OIDC_OP_JWKS_ENDPOINT` | Clés publiques — requis avec `RS256` |
| `OIDC_RP_SIGN_ALGO` | `RS256` par défaut |
| `OIDC_CREATE_USER` | `False` : seuls les comptes déjà créés peuvent se connecter |

**URL de rappel à déclarer chez le fournisseur :**

```
https://<votre-domaine>/oidc/callback/
```

En développement : `http://localhost:5907/oidc/callback/`.

**`OIDC_CREATE_USER`, le réglage qui compte.** Laissé à `False`, une personne
inconnue du fournisseur d'identité ne peut pas s'ouvrir un compte : il faut
l'avoir créée au préalable dans `/comptes/`, avec la même adresse e-mail. C'est
le réglage sûr lorsque le fournisseur n'est pas dédié à cette application —
avec Google, par exemple, `True` autoriserait n'importe quel compte Google du
monde à entrer.

### 6.2 Google

1. Ouvrir [Google Cloud Console](https://console.cloud.google.com/) et créer un
   projet (ou en réutiliser un).
2. **API et services → Écran de consentement OAuth** : renseigner le nom de
   l'application et l'e-mail d'assistance. Type *Externe* si les comptes ne sont
   pas dans un domaine Google Workspace.
3. **API et services → Identifiants → Créer des identifiants → ID client OAuth**,
   type *Application Web*.
4. Dans **URI de redirection autorisés**, ajouter
   `https://<votre-domaine>/oidc/callback/`.
5. Reporter l'identifiant et le secret obtenus dans `.env` :

```env
OIDC_ENABLED=True
OIDC_PROVIDER_NAME=Google
OIDC_RP_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
OIDC_RP_CLIENT_SECRET=xxxxxxxx
OIDC_RP_SIGN_ALGO=RS256
OIDC_OP_AUTHORIZATION_ENDPOINT=https://accounts.google.com/o/oauth2/v2/auth
OIDC_OP_TOKEN_ENDPOINT=https://oauth2.googleapis.com/token
OIDC_OP_USER_ENDPOINT=https://openidconnect.googleapis.com/v1/userinfo
OIDC_OP_JWKS_ENDPOINT=https://www.googleapis.com/oauth2/v3/certs
OIDC_CREATE_USER=False
```

6. Redémarrer l'application. Le bouton « Se connecter avec Google » apparaît sur
   la page de connexion.

### 6.3 Fournisseur générique (Keycloak, Authentik, Azure AD, Okta…)

Tout fournisseur OpenID Connect convient. Ses URL se lisent dans son document de
découverte, généralement à
`https://<fournisseur>/.well-known/openid-configuration` : y relever
`authorization_endpoint`, `token_endpoint`, `userinfo_endpoint` et `jwks_uri`.

Exemple avec Keycloak (realm `gym`) :

```env
OIDC_ENABLED=True
OIDC_PROVIDER_NAME=Keycloak
OIDC_RP_CLIENT_ID=ultimate-gym-generator
OIDC_RP_CLIENT_SECRET=xxxxxxxx
OIDC_OP_AUTHORIZATION_ENDPOINT=https://sso.exemple.fr/realms/gym/protocol/openid-connect/auth
OIDC_OP_TOKEN_ENDPOINT=https://sso.exemple.fr/realms/gym/protocol/openid-connect/token
OIDC_OP_USER_ENDPOINT=https://sso.exemple.fr/realms/gym/protocol/openid-connect/userinfo
OIDC_OP_JWKS_ENDPOINT=https://sso.exemple.fr/realms/gym/protocol/openid-connect/certs
OIDC_CREATE_USER=True
```

Le fournisseur étant ici dédié à l'organisation, `OIDC_CREATE_USER=True` est
raisonnable : toute personne qu'il authentifie a vocation à entrer.

### 6.4 Ce que le SSO renseigne, et ce qu'il ne touche pas

Le prénom, le nom et l'adresse e-mail proviennent du fournisseur et sont
rafraîchis à chaque connexion. Le sexe, la taille, le poids et l'avatar restent
la propriété de l'utilisateur : une reconnexion SSO ne les écrase jamais.

### 6.5 Diagnostic

| Symptôme | Piste |
|---|---|
| `redirect_uri_mismatch` | L'URI déclarée chez le fournisseur doit correspondre exactement, barre oblique finale comprise. |
| Retour sur la page de connexion sans message | `OIDC_CREATE_USER=False` et aucun compte local ne porte cette adresse e-mail. Créer le compte dans `/comptes/`. |
| Erreur de vérification de signature | `OIDC_OP_JWKS_ENDPOINT` absent alors que `OIDC_RP_SIGN_ALGO=RS256`. |
| Le bouton n'apparaît pas | `OIDC_ENABLED` n'est pas à `True`, ou l'application n'a pas été redémarrée. |
| `ImproperlyConfigured` au démarrage | `OIDC_ENABLED=True` mais une variable `OIDC_*` obligatoire est vide. |

---

## 7. Mise à jour

```bash
git pull
pip install -r requirements.txt
make css
python manage.py migrate
python manage.py collectstatic --noinput
```

Redémarrer le serveur applicatif ensuite.

**Garde-fou (issue #171).** La feuille de style n'est pas versionnée : elle se
recompile sur place (`make css`) puis se publie (`collectstatic`). Hors
`DJANGO_DEBUG`, l'application refuse de fonctionner si l'une des deux étapes
manque — d'où `make css` en tête :

- les commandes `manage.py` (`migrate`, `collectstatic`…) s'arrêtent sur
  l'erreur `core.E001` si `app.css` est absente ou plus ancienne qu'un gabarit
  ou qu'une feuille de `assets/css/` ;
- Gunicorn refuse de démarrer (`ImproperlyConfigured` dans le journal du
  service) dans ce même cas, ou si la copie publiée diffère de la feuille
  compilée. Le message dit quoi lancer.

Toujours compiler par `make css`, pas par `tailwindcss` directement : Tailwind
ne réécrit pas une sortie inchangée, et `make css` la marque à jour.
`DJANGO_STYLESHEET_CHECK=False` coupe le garde-fou, en dépannage seulement.

> ⚠️ Le module Apple Santé a été retiré (issue #168) : la migration
> `accounts.0008_remove_apple_health` supprime **définitivement** ses tables
> (poids, activités, pas, clés API d'ingestion). Copier le fichier de base
> (`DJANGO_DB_PATH`) avant `migrate` pour en garder une trace.

---

## 8. Déploiement en conteneur (Komodo)

### 8.1 Principe

- **Une image, construite par la CI** à chaque fusion dans `main` et publiée sur
  `ghcr.io/lenoirpatrick/ultimate_gym_generator` (étiquettes `latest` et
  identifiant du commit), pour **amd64 et arm64**. Sur Raspberry Pi, un système
  **64 bits** est requis : le CLI Tailwind n'existe pas en 32 bits.
- La feuille de style est compilée et les statiques publiés **dans l'image** :
  plus de `make css` ni de `collectstatic` à lancer sur le serveur.
- **Tout ce qui persiste vit dans `/data`** : la base (`/data/db.sqlite3`) et
  les médias (`/data/media` — avatars, illustrations du catalogue). Le reste de
  l'image se remplace à chaque mise à jour.
- Au démarrage, le conteneur applique les **migrations**, recopie les
  **illustrations du catalogue absentes** du volume média
  (`sync_exercise_images`, issue #182 — seuls les fichiers manquants, rien
  n'est écrit en base), puis lance Gunicorn sur le port 5907
  (`docker/entrypoint.sh`). Le catalogue lui-même n'est jamais chargé d'office :
  une installation neuve passe par l'écran de chargement. Une **sonde de santé** interroge
  `/healthz` toutes les 30 s.
- Le conteneur tourne sous l'**uid 1000**, sans droits root.

Fichiers : `Dockerfile`, `compose.yaml`, `docker/` et
`.github/workflows/image.yml`.

### 8.2 Créer la Stack

Dans Komodo, **Stacks → New Stack** :

1. **Nom** : par exemple `ugg` ; **Server** : la machine qui l'hébergera.
2. **Source** : *Git repo* — `github.com`, dépôt
   `lenoirpatrick/ultimate_gym_generator`, branche `main`, fichier
   `compose.yaml` (celui de la racine).
3. **Environment** : les variables ci-dessous. Komodo les écrit dans un `.env` à
   côté du fichier compose, qui les transmet au conteneur. Sans
   `DJANGO_SECRET_KEY` ou `CREDENTIALS_ENCRYPTION_KEY`, le déploiement est
   refusé plutôt que de démarrer une application inutilisable.

   ```dotenv
   DJANGO_SECRET_KEY=…
   CREDENTIALS_ENCRYPTION_KEY=…            # la MÊME qu'avant : voir § 8.3
   DJANGO_ALLOWED_HOSTS=192.168.1.54       # adresses ou noms qui servent l'application
   DJANGO_CSRF_TRUSTED_ORIGINS=http://192.168.1.54:5907
   UGG_DATA_DIR=/srv/ugg                   # dossier de l'hôte ; volume nommé si absent
   # UGG_PORT=5907                         # port publié sur l'hôte
   # UGG_IMAGE_TAG=latest                  # ou un identifiant de commit pour figer
   # GUNICORN_WORKERS=2
   ```

   Les deux secrets se rangent de préférence dans **Settings → Variables**,
   case *secret* cochée (valeur masquée dans les journaux, invisible des
   non-administrateurs), puis s'interpolent dans l'environnement de la Stack :
   `DJANGO_SECRET_KEY = [[UGG_SECRET_KEY]]`.

   Les autres variables de [§ 1](#1-variables-de-configuration) (`DJANGO_TIME_ZONE`,
   SSO `OIDC_*`…) s'ajoutent de la même façon ; `compose.yaml` liste celles qu'il
   transmet. `DJANGO_DEBUG` reste à `False` (défaut) : la page d'erreur détaillée
   expose des réglages internes.
4. Activer la **vérification des mises à jour d'image** (*Poll for Updates*) et,
   si souhaité, le **redéploiement automatique** (*Auto Update*). Les deux
   passent par la procédure *Global Auto Update* de Komodo, planifiée une fois
   par jour (03:00 par défaut) : une fusion dans `main` arrive en production à
   son prochain passage, ou tout de suite avec **Redeploy**. Pas de webhook
   GitHub *deploy* sur push : il partirait avant que la CI ait publié l'image.
5. **Deploy**. Le premier démarrage applique les migrations ; la Stack passe
   *healthy* une fois Gunicorn à l'écoute.

Premier compte, sur une base neuve : l'écran d'amorçage (`/bienvenue/`) le crée
à la première visite. En ligne de commande, depuis un terminal de conteneur
Komodo (service `app` de la Stack, mode *Exec*) ou depuis l'hôte :

```bash
docker exec -it ugg-app-1 python manage.py createsuperuser
```

### 8.3 Reprendre l'installation existante

Depuis une installation locale (virtualenv + Gunicorn sous systemd) :

1. **Arrêter l'ancien service** et libérer le port 5907 :
   `sudo systemctl disable --now <service>`.
2. **Sauvegarder la base** — le premier démarrage du conteneur appliquera les
   migrations en attente, dont la suppression des données Apple Santé (§ 7).
3. **Copier les données** dans le dossier de `UGG_DATA_DIR`, au propriétaire du
   conteneur :

   ```bash
   sudo mkdir -p /srv/ugg
   sudo cp ~/app/ultimate_gym_generator/db.sqlite3 /srv/ugg/
   sudo cp -r ~/app/ultimate_gym_generator/media /srv/ugg/
   sudo chown -R 1000:1000 /srv/ugg
   ```

   (Chemins à adapter si l'ancien `.env` définissait `DJANGO_DB_PATH` ou
   `DJANGO_MEDIA_ROOT`.) Sans copie de `media`, les illustrations du catalogue
   reviennent seules au démarrage du conteneur ; seuls les avatars seraient
   perdus.
4. **Reprendre les deux secrets de l'ancien `.env`**, à l'identique :
   `DJANGO_SECRET_KEY` (sans quoi toutes les sessions sont perdues) et surtout
   `CREDENTIALS_ENCRYPTION_KEY` — c'est elle qui déchiffre les clés d'IA et le
   jeton Home Assistant en base. Une autre clé les rend illisibles : les écrans
   de configuration le signalent et demandent de les ressaisir (issue #173).
   Attention à une ligne `CLÉ =valeur` (espace avant `=`) dans l'ancien `.env` :
   django-environ l'ignorait, la clé réellement utilisée venait alors d'ailleurs.
5. Créer et déployer la Stack (§ 8.2), puis vérifier une séance, les conseils
   IA et la carte Home Assistant.

### 8.4 Mise à jour

- Fusion dans `main` → la CI publie la nouvelle image → Komodo la tire et
  redéploie (automatiquement si *Auto update* est actif, sinon **Redeploy**).
- Les migrations passent seules au démarrage. Sauvegarder `/srv/ugg/db.sqlite3`
  avant une mise à jour qui en annonce une destructive.
- Revenir en arrière : `UGG_IMAGE_TAG=<identifiant du commit précédent>`, puis
  redéployer (sans défaire une migration déjà appliquée).

### 8.5 Construire l'image sur place

Sans passer par GHCR (dépôt modifié localement, image pas encore publiée) :

```bash
docker compose up -d --build
```

Sur un Raspberry Pi, comptez quelques minutes. Komodo propose la même chose
côté Stack (option de construction avant déploiement).

### 8.6 Diagnostic

| Symptôme | Piste |
|---|---|
| Déploiement refusé : « DJANGO_SECRET_KEY manquante » | Variable absente de l'environnement de la Stack. |
| `denied` / `manifest unknown` au téléchargement de l'image | Paquet GHCR encore privé après sa première publication : le rendre public (GitHub → Packages → *Package settings* → visibilité), ou déclarer un compte de registre dans Komodo. |
| `exec format error` | Système 32 bits sur le Raspberry Pi : un système 64 bits est requis. |
| Conteneur qui redémarre en boucle, `Permission denied` sur `/data` | `sudo chown -R 1000:1000 /srv/ugg`. |
| `Bad Request (400)` | L'adresse utilisée n'est pas dans `DJANGO_ALLOWED_HOSTS`. |
| Erreur CSRF (403) à la connexion | `DJANGO_CSRF_TRUSTED_ORIGINS` doit reprendre l'adresse exacte, schéma et port compris (`http://192.168.1.54:5907`). |
| Alerte « ne se déchiffre plus » dans Configuration | `CREDENTIALS_ENCRYPTION_KEY` différente de celle d'origine (§ 8.3, point 4). |
| Illustrations d'exercices en 404 | Redémarrer le conteneur : il recopie les fichiers absents de `/data/media` (journal « Illustrations copiées : … »). Hors conteneur : `python manage.py sync_exercise_images`. |
| Stack *unhealthy* | Journal du conteneur dans Komodo : une migration en échec ou une erreur de configuration y est écrite en clair. |

