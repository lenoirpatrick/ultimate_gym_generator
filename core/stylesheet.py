"""Garde-fou sur la feuille de style compilée (issue #171).

`core/static/core/css/app.css` n'est pas versionné : il est recompilé sur
place (`make css`) puis publié (`collectstatic`). Une étape oubliée lors
d'une mise à jour laisse l'application tourner avec une ancienne feuille,
sans le moindre signal — des pans entiers de l'interface perdent alors leurs
styles. Ce module détecte ces deux oublis ; `core.checks` et `config.wsgi`
décident quoi en faire.

« Périmée » se lit à la date de modification : `git pull` réécrit les
fichiers qu'il change, qui deviennent plus récents que la dernière
compilation. Les sources sont celles que Tailwind lit — les feuilles de
`assets/css/` et les gabarits, d'où il tire les classes utilitaires.
"""

from pathlib import Path

#: Feuille compilée, relative à la racine du projet — cible de `make css`.
COMPILED = Path("core/static/core/css/app.css")
#: Même feuille, relative à `STATIC_ROOT` une fois publiée.
COLLECTED = Path("core/css/app.css")


def _sources(base_dir: Path) -> list[Path]:
    return [*(base_dir / "assets/css").glob("*.css"), *base_dir.glob("*/templates/**/*.html")]


def build_problems(base_dir: Path) -> list[str]:
    """Feuille absente, ou plus ancienne qu'une de ses sources : `make css` oublié."""
    compiled = base_dir / COMPILED
    if not compiled.exists():
        return [f"{COMPILED.as_posix()} est absente : lancer `make css`."]

    built_at = compiled.stat().st_mtime
    stale = sorted(
        source.relative_to(base_dir).as_posix()
        for source in _sources(base_dir)
        if source.stat().st_mtime > built_at
    )
    if not stale:
        return []
    shown = ", ".join(stale[:3]) + (f" et {len(stale) - 3} autre(s)" if len(stale) > 3 else "")
    return [
        f"{COMPILED.as_posix()} est plus ancienne que ses sources ({shown}) : lancer `make css`."
    ]


def publish_problems(base_dir: Path, static_root: Path) -> list[str]:
    """Copie publiée absente ou différente de la feuille compilée : `collectstatic` oublié.

    Compare le contenu plutôt que les dates : `collectstatic` ne recopie un
    fichier que s'il a changé, une date ne dirait rien de fiable.
    """
    compiled = base_dir / COMPILED
    collected = static_root / COLLECTED
    if not compiled.exists():
        return []  # Déjà signalé par build_problems.
    if not collected.exists() or collected.read_bytes() != compiled.read_bytes():
        return [
            f"La feuille publiée ({collected}) ne correspond pas à {COMPILED.as_posix()} : "
            "lancer `python manage.py collectstatic --noinput`."
        ]
    return []
