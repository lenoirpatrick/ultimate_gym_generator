"""Séances : historique, composition, consultation."""

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F, OrderBy
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from aiproviders.clients import get_active_client
from exercises import catalog, translation
from exercises.models import Exercise, Favorite, UnavailableExercise
from homeassistant import models as home_assistant

from . import coaching, generator, timer
from .forms import WorkoutForm
from .models import MAX_RATING, Workout, WorkoutExercise

logger = logging.getLogger(__name__)

#: Libellé affiché de chaque matériel, valeur brute en clé.
EQUIPMENT_LABELS: dict[str, str] = dict(Exercise.Equipment.choices)


def _annotate_equipment(workouts: list[Workout]) -> None:
    """Pose le matériel réellement utilisé par chaque séance (issue #107).

    `workout.equipment` : couples `(valeur, libellé)` triés par libellé, pour
    les icônes de la carte (issue #154) ; `workout.equipment_labels` : les
    seuls libellés, pour la recherche texte.

    Une seule requête pour tout l'historique plutôt qu'une par séance — même
    mécanique que `_annotate_favorites` ci-dessous, attribut posé à la volée
    sur des instances déjà chargées.
    """
    items = WorkoutExercise.objects.filter(workout__in=workouts).select_related("exercise")
    by_workout: dict[int, dict[str, str]] = {workout.pk: {} for workout in workouts}
    for item in items:
        # Une fiche sans matériel renseigné se fait au poids du corps.
        value = item.exercise.equipment or Exercise.Equipment.BODY_ONLY
        by_workout[item.workout_id][value] = EQUIPMENT_LABELS.get(value, value)
    for workout in workouts:
        workout.equipment = sorted(by_workout[workout.pk].items(), key=lambda pair: pair[1])
        workout.equipment_labels = [label for _value, label in workout.equipment]


def _matches_search(workout: Workout, query: str) -> bool:
    """Recherche texte (issue #116) : nom, format, muscles et matériel.

    En Python plutôt qu'en SQL : le format est stocké sous son code, pas son
    libellé affiché, et le matériel est calculé (`_annotate_equipment`). Un
    historique personnel reste assez petit pour que ce soit sans conséquence.
    """
    haystack = " ".join(
        [
            workout.display_name,
            workout.get_format_display(),
            *(muscle.name for muscle in workout.muscles.all()),
            *workout.equipment_labels,
        ]
    ).casefold()
    return query.casefold() in haystack


#: Tris proposés sur l'historique (issue #119), le premier par défaut. La
#: durée triée est celle réellement planifiée — celle qu'affiche la carte —,
#: pas la durée demandée ; à durée égale, la plus récente reste en tête.
#: « Faites récemment » suit la date de dernière exécution (issue #120) ; les
#: séances jamais menées au bout passent en fin de liste. « Mieux notées »
#: (issue #191) laisse les séances sans note en fin de liste, comme une note
#: de zéro.
SORT_ORDERS: dict[str, tuple[str, tuple[str | OrderBy, ...]]] = {
    "recentes": ("Plus récentes", ("-created_at",)),
    "faites": ("Faites récemment", (F("last_performed_at").desc(nulls_last=True), "-created_at")),
    "courtes": ("Plus courtes", ("planned_seconds", "-created_at")),
    "longues": ("Plus longues", ("-planned_seconds", "-created_at")),
    "notees": ("Mieux notées", ("-rating", "-created_at")),
}
DEFAULT_SORT = "recentes"

#: Tranches de durée filtrables sur l'historique (issue #153) : libellé et
#: bornes en minutes, `(min exclu, max inclus)`, `None` pour « sans borne ».
#: Comme pour le tri, la durée filtrée est celle qu'affiche la carte
#: (`planned_minutes`), jamais la durée demandée à la composition.
DURATION_RANGES: dict[str, tuple[str, int | None, int | None]] = {
    "courte": ("≤ 20 min", None, 20),
    "moyenne": ("21 à 40 min", 20, 40),
    "longue": ("> 40 min", 40, None),
}


def _in_duration_ranges(workout: Workout, keys: list[str]) -> bool:
    """Vrai si la durée affichée tombe dans l'une des tranches (OU entre elles)."""
    minutes = workout.planned_minutes
    for key in keys:
        _label, low, high = DURATION_RANGES[key]
        if (low is None or minutes > low) and (high is None or minutes <= high):
            return True
    return False


def _list_context(user, params: QueryDict) -> dict:
    """Séances filtrées et triées selon `params`, avec l'état des critères.

    Partagé par la liste et la suppression depuis la liste (issue #167) : les
    critères voyagent en GET pour l'une, dans le corps du POST (`hx-include`)
    pour l'autre — une seule logique de filtrage pour les deux.
    """
    favorites_only = params.get("favoris") == "1"
    search_query = params.get("q", "").strip()
    selected_zones = [z for z in params.getlist("zone") if z in catalog.QUICK_ZONES]
    selected_durations = [d for d in params.getlist("duree") if d in DURATION_RANGES]
    sort = params.get("tri", DEFAULT_SORT)
    if sort not in SORT_ORDERS:
        sort = DEFAULT_SORT

    workouts_qs = (
        Workout.objects.filter(user=user)
        .prefetch_related("muscles")
        .order_by(*SORT_ORDERS[sort][1])
    )
    if favorites_only:
        workouts_qs = workouts_qs.filter(is_favorite=True)
    if selected_zones:
        # Plusieurs zones s'additionnent (OU), comme les critères du catalogue.
        slugs = [slug for z in selected_zones for slug in catalog.QUICK_ZONES[z][1]]
        workouts_qs = workouts_qs.filter(muscles__slug__in=slugs).distinct()

    workouts = list(workouts_qs)
    _annotate_equipment(workouts)
    if search_query:
        workouts = [w for w in workouts if _matches_search(w, search_query)]
    if selected_durations:
        # En Python, sur la durée arrondie qu'affiche la carte : une borne SQL
        # sur les secondes classerait 20 min 20 s dans « 21 à 40 min ».
        workouts = [w for w in workouts if _in_duration_ranges(w, selected_durations)]

    return {
        "workouts": workouts,
        "favorites_only": favorites_only,
        "search_query": search_query,
        "selected_zones": selected_zones,
        "selected_durations": selected_durations,
        "durations": [
            {"key": key, "label": label, "checked": key in selected_durations}
            for key, (label, _low, _high) in DURATION_RANGES.items()
        ],
        "zones": [
            {"key": key, "label": label, "checked": key in selected_zones}
            for key, (label, _slugs) in catalog.QUICK_ZONES.items()
        ],
        "sort_options": [
            {"value": key, "label": label, "selected": key == sort}
            for key, (label, _ordering) in SORT_ORDERS.items()
        ],
    }


@login_required
def workout_list(request: HttpRequest) -> HttpResponse:
    """Séances passées de l'utilisateur, la plus récente en tête par défaut.

    Même vue pour la page entière et, en HTMX, le seul bloc de résultats — voir
    exercises.views.exercise_list pour le même principe.
    """
    context = _list_context(request.user, request.GET)
    if request.headers.get("HX-Request"):
        return render(request, "workouts/partials/workout_results.html", context)
    return render(request, "workouts/workout_list.html", context)


@login_required
def workout_create(request: HttpRequest) -> HttpResponse:
    """Composition d'une séance à partir des paramètres saisis."""
    if request.method == "POST":
        form = WorkoutForm(request.POST, user=request.user)
        if form.is_valid():
            try:
                workout = generator.generate(
                    user=request.user,
                    duration_minutes=form.cleaned_data["duration_minutes"],
                    workout_format=form.cleaned_data["workout_format"],
                    muscles=[m.slug for m in form.cleaned_data["muscles"]],
                    favorites_ratio=form.cleaned_data["favorites_ratio"],
                    work_seconds=form.cleaned_data["work_seconds"],
                    rest_seconds=form.cleaned_data["rest_seconds"],
                    peak_reps=form.cleaned_data["peak_reps"],
                    recovery_seconds=form.cleaned_data["recovery_seconds"],
                    equipment=form.cleaned_data.get("equipment"),
                    name=form.cleaned_data.get("name", ""),
                    low_ceiling=form.cleaned_data["low_ceiling"],
                )
            except generator.GenerationError as exc:
                # Le catalogue ne peut rien produire pour ces critères : c'est la
                # demande qu'il faut corriger, pas une panne à masquer.
                form.add_error(None, str(exc))
            else:
                return redirect("workouts:detail", pk=workout.pk)
    else:
        form = WorkoutForm(user=request.user)

    return render(request, "workouts/workout_form.html", {"form": form})


def _annotate_favorites(user, items: list[WorkoutExercise]) -> None:
    """Pose `exercise.is_favorite` sur chaque exercice du déroulé (issue #64).

    Même mécanique que `exercises.views.translate_exercise` (attribut posé à
    la volée) plutôt qu'un `annotate()` de requête : les exercices sont déjà
    préchargés, une seule requête suffit à récupérer les ids favoris.
    """
    favorite_ids = set(
        Favorite.objects.filter(
            user=user, exercise_id__in=[item.exercise_id for item in items]
        ).values_list("exercise_id", flat=True)
    )
    for item in items:
        item.exercise.is_favorite = item.exercise_id in favorite_ids


def _annotate_body_regions(items: list[WorkoutExercise]) -> None:
    """Pose `exercise.body_regions` : régions à éclairer sur l'iconographie
    corporelle, sous la durée de chaque exercice (issue #108)."""
    for item in items:
        item.exercise.body_regions = catalog.body_regions(item.exercise.primary_muscles.all())


@login_required
def workout_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """Déroulé d'une séance. Filtré sur l'utilisateur : une séance ne se partage pas."""
    workout = get_object_or_404(
        Workout.objects.prefetch_related(
            "muscles", "items__exercise", "items__exercise__primary_muscles"
        ),
        pk=pk,
        user=request.user,
    )
    items = list(workout.items.all())
    _annotate_favorites(request.user, items)
    _annotate_body_regions(items)
    can_translate = get_active_client() is not None
    pending = len(_untranslated_exercises(items)) if can_translate else 0
    context = {
        "workout": workout,
        # Bouton de traduction unitaire du rappel d'exercice (issue #31) :
        # un seul calcul par écran plutôt qu'un par exercice du déroulé.
        "can_translate": can_translate,
        # Traduction automatique des consignes encore en anglais (issue #155).
        "translation_queue": {"done": 0, "total": pending} if pending else None,
        # Déroulé chronométré du minuteur de suivi (issue #35).
        "timeline": timer.build_timeline(workout),
        # Aperçu des entités Home Assistant avant de lancer la séance (issue
        # #133), et bandeau Maison dans le minuteur (issue #134).
        "home_assistant_entities": home_assistant.workout_entities(),
        "home_assistant_in_timer": home_assistant.timer_enabled(),
        **_recovery_ruler_context(workout),
    }
    return render(request, "workouts/workout_detail.html", context)


def _untranslated_exercises(items: list[WorkoutExercise]) -> list[Exercise]:
    """Exercices du déroulé aux consignes encore en anglais, dans l'ordre, sans doublon."""
    pending: dict[int, Exercise] = {}
    for item in items:
        exercise = item.exercise
        if exercise.instructions and not exercise.instructions_fr:
            pending.setdefault(exercise.pk, exercise)
    return list(pending.values())


def _queue_counter(raw: str | None) -> int:
    try:
        return max(0, int(raw or 0))
    except ValueError:
        return 0


@login_required
@require_POST
def workout_translate_next(request: HttpRequest, pk: int) -> HttpResponse:
    """Traduit le prochain exercice de la séance encore en anglais (issue #155).

    Une fiche par requête, la suivante partant à l'arrivée de la réponse. Un
    habillage, comme les conseils : sans rien à traduire, sans fournisseur ou
    au premier échec, la réponse est vide et la file s'arrête sans message —
    le bouton « Traduire cette fiche » reste là pour réessayer à la main.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    items = list(workout.items.select_related("exercise"))
    pending = _untranslated_exercises(items)
    if not pending:
        return HttpResponse("")

    exercise = pending[0]
    try:
        exercise.instructions_fr = translation.translate_or_raise(exercise.instructions)
    except translation.TranslationError:
        logger.info("Traduction automatique interrompue sur %s", exercise.slug, exc_info=True)
        return HttpResponse("")
    exercise.save(update_fields=["instructions_fr"])

    done = _queue_counter(request.POST.get("done")) + 1
    remaining = len(pending) - 1
    # Le total suit la séance : un exercice changé en cours de route peut
    # ajouter une fiche à traduire.
    total = max(_queue_counter(request.POST.get("total")), done + remaining)
    return render(
        request,
        "workouts/partials/translation_step.html",
        {
            "workout": workout,
            "queue": {"done": done, "total": total} if remaining else None,
            "exercise": exercise,
            "items": [item for item in items if item.exercise_id == exercise.pk],
        },
    )


@login_required
def workout_coaching(request: HttpRequest, pk: int) -> HttpResponse:
    """Conseils du coach, chargés après la séance.

    En différé parce qu'un appel au fournisseur prend quelques secondes : la
    séance, elle, est prête tout de suite et ne doit pas attendre.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    notes = coaching.write_notes(workout)

    return render(request, "workouts/partials/coaching.html", {"workout": workout, "notes": notes})


@login_required
@require_POST
def workout_coaching_refresh(request: HttpRequest, pk: int) -> HttpResponse:
    """Régénère les conseils du coach à la demande (issue #29 suite).

    Contrairement au chargement automatique, un échec ici reste visible :
    l'action est volontaire, pas une récupération en arrière-plan — même
    principe que exercises.views.translate_exercise. Les conseils déjà
    enregistrés restent affichés si le rafraîchissement échoue.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    failed = coaching.refresh_notes(workout) is None

    return render(
        request,
        "workouts/partials/coaching.html",
        {"workout": workout, "notes": workout.coaching_notes, "coaching_failed": failed},
    )


#: Doit rester égal à `max_length` du champ `Workout.name` — voir la troncature
#: défensive dans `workout_rename`.
NAME_MAX_LENGTH = 80


@login_required
@require_POST
def workout_rename(request: HttpRequest, pk: int) -> HttpResponse:
    """Renomme une séance. Un nom vide revient à l'intitulé du format.

    Pas de `Form` pour un seul champ facultatif : la longueur est tronquée
    défensivement plutôt que de faire échouer l'envoi pour un enjeu si faible.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    workout.name = request.POST.get("name", "").strip()[:NAME_MAX_LENGTH]
    workout.save(update_fields=["name"])

    if request.headers.get("HX-Request"):
        return render(request, "workouts/partials/name.html", {"workout": workout})
    return redirect("workouts:detail", pk=workout.pk)


def _recovery_ruler_context(workout: Workout) -> dict:
    """Cases de la règle d'édition du repos entre les tours (issue #44 suite).

    `workout.recovery_seconds` ne correspond pas toujours à un cran de la
    règle (la Pyramide n'a aucune récupération par défaut, hors plage) :
    `RECOVERY_RULER_DEFAULT` sert alors de repli à l'affichage plutôt que de
    ne rien cocher.
    """
    selected = workout.recovery_seconds
    if selected not in generator.RECOVERY_RULER_SECONDS:
        selected = generator.RECOVERY_RULER_DEFAULT
    return {
        "recovery_choices": generator.RECOVERY_RULER_SECONDS,
        "recovery_selected": selected,
    }


@login_required
@require_POST
def workout_recovery(request: HttpRequest, pk: int) -> HttpResponse:
    """Modifie le repos entre les tours/blocs de la séance (issue #44 suite).

    Distinct du repos entre chaque exercice (`WorkoutExercise.rest_seconds`),
    qui ne se règle plus que par la génération. Sans `Form` : la règle graduée
    ne soumet normalement qu'une valeur valide, bornée ici par sécurité.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    try:
        seconds = int(request.POST.get("recovery_seconds", ""))
    except ValueError:
        seconds = workout.recovery_seconds or generator.RECOVERY_RULER_DEFAULT
    lowest, highest = min(generator.RECOVERY_RULER_SECONDS), max(generator.RECOVERY_RULER_SECONDS)
    seconds = max(lowest, min(highest, seconds))

    workout.recovery_seconds = seconds
    workout.save(update_fields=["recovery_seconds"])

    context = {"workout": workout, **_recovery_ruler_context(workout)}
    if request.headers.get("HX-Request"):
        return render(request, "workouts/partials/recovery.html", context)
    return redirect("workouts:detail", pk=workout.pk)


def _render_exercise_item(
    request: HttpRequest, item: WorkoutExercise, **extra: object
) -> HttpResponse:
    """Ligne du déroulé remplacée, avec le minuteur remis à jour hors cible (issue #130).

    La séance est relue depuis la base : la timeline du minuteur doit refléter
    l'exercice remplaçant, pas le déroulé chargé avec la page.
    """
    _annotate_favorites(request.user, [item])
    _annotate_body_regions([item])
    workout = Workout.objects.prefetch_related(
        "items__exercise", "items__exercise__primary_muscles"
    ).get(pk=item.workout_id)
    # La timeline porte une bascule favori par exercice (issue #183).
    _annotate_favorites(request.user, list(workout.items.all()))

    return render(
        request,
        "workouts/partials/exercise_item_response.html",
        {
            "item": item,
            "can_translate": get_active_client() is not None,
            "workout": workout,
            **extra,
        },
    )


@login_required
@require_POST
def workout_exercise_refresh(request: HttpRequest, pk: int, item_pk: int) -> HttpResponse:
    """Remplace un exercice de la séance par un autre compatible (issue #44).

    Sans `Form` : une seule action, rien à valider — même principe d'échec
    silencieux que `exercises.views.translate_exercise`.
    """
    item = get_object_or_404(
        WorkoutExercise.objects.select_related("workout", "exercise"),
        pk=item_pk,
        workout_id=pk,
        workout__user=request.user,
    )
    failed = False
    try:
        generator.refresh_exercise(item)
    except generator.GenerationError:
        failed = True
    return _render_exercise_item(request, item, refresh_failed=failed)


@login_required
@require_POST
def workout_exercise_unavailable(request: HttpRequest, pk: int, item_pk: int) -> HttpResponse:
    """Écarte l'exercice faute de matériel, puis le remplace dans la séance (issue #127).

    L'exclusion vaut pour toutes les séances à venir (`UnavailableExercise`),
    pas seulement celle-ci ; elle se lève depuis l'écran Mon matériel. Si
    aucun remplaçant n'existe, l'exercice reste affiché mais l'exclusion est
    enregistrée quand même : la prochaine séance ne le proposera plus.
    """
    item = get_object_or_404(
        WorkoutExercise.objects.select_related("workout", "exercise"),
        pk=item_pk,
        workout_id=pk,
        workout__user=request.user,
    )
    excluded = item.exercise
    UnavailableExercise.objects.get_or_create(user=request.user, exercise=excluded)
    failed = False
    try:
        generator.refresh_exercise(item)
    except generator.GenerationError:
        failed = True
    return _render_exercise_item(request, item, refresh_failed=failed, excluded_exercise=excluded)


@login_required
@require_POST
def workout_performed(request: HttpRequest, pk: int) -> HttpResponse:
    """Enregistre la fin d'une exécution complète de la séance (issue #120).

    Appelée par le minuteur (`workout_timer.js`) quand le dernier pas est
    atteint, avec `done` — le nombre de pas d'effort réellement effectués.
    Une séance dont trop d'efforts ont été passés n'est pas comptée
    (`timer.is_performed`, issue #120 suite). Rend dans tous les cas la
    mention « Dernière exécution » de l'écran de détail resté derrière la
    modale, `data-counted` indiquant au minuteur si la date a été posée.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    try:
        done = max(0, int(request.POST.get("done", "")))
    except ValueError:
        done = 0

    counted = timer.is_performed(workout, done)
    if counted:
        workout.last_performed_at = timezone.now()
        workout.save(update_fields=["last_performed_at"])

    return render(
        request,
        "workouts/partials/last_performed.html",
        {"workout": workout, "counted": counted},
    )


@login_required
@require_POST
def workout_toggle_favorite(request: HttpRequest, pk: int) -> HttpResponse:
    """Bascule le favori d'une séance et rend le bouton dans son nouvel état."""
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    workout.is_favorite = not workout.is_favorite
    workout.save(update_fields=["is_favorite"])

    return render(
        request,
        "workouts/partials/favorite_button.html",
        {"workout": workout},
    )


@login_required
@require_POST
def workout_rate(request: HttpRequest, pk: int) -> HttpResponse:
    """Note une séance de 0 à 5 étoiles (issue #191) ; 0 retire la note."""
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    try:
        rating = int(request.POST.get("note", ""))
    except ValueError:
        return HttpResponseBadRequest("Note invalide.")
    if not 0 <= rating <= MAX_RATING:
        return HttpResponseBadRequest("Note invalide.")
    workout.rating = rating
    workout.save(update_fields=["rating"])

    if request.headers.get("HX-Request"):
        return render(request, "workouts/partials/rating.html", {"workout": workout})
    return redirect("workouts:detail", pk=workout.pk)


@login_required
@require_POST
def workout_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Supprime une séance, depuis son écran de détail ou depuis la liste.

    Depuis la liste (HTMX, issue #167), les critères courants voyagent dans le
    corps de la requête (`hx-include` sur le formulaire de filtre) : la vue
    rend la liste telle qu'elle était, moins la séance supprimée, avec un
    message de confirmation en tête plutôt qu'une redirection.
    """
    workout = get_object_or_404(Workout, pk=pk, user=request.user)
    name = workout.display_name
    workout.delete()
    if request.headers.get("HX-Request"):
        context = {**_list_context(request.user, request.POST), "deleted_name": name}
        return render(request, "workouts/partials/workout_results.html", context)
    messages.success(request, "Séance supprimée.")
    return redirect("workouts:list")
