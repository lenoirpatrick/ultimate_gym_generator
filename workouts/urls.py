from django.urls import path

from . import views

app_name = "workouts"

urlpatterns = [
    path("", views.workout_list, name="list"),
    path("nouvelle/", views.workout_create, name="create"),
    path("<int:pk>/", views.workout_detail, name="detail"),
    path("<int:pk>/conseils/", views.workout_coaching, name="coaching"),
    path("<int:pk>/conseils/rafraichir/", views.workout_coaching_refresh, name="coaching_refresh"),
    path("<int:pk>/traduction/", views.workout_translate_next, name="translate_next"),
    path("<int:pk>/renommer/", views.workout_rename, name="rename"),
    path("<int:pk>/repos-entre-tours/", views.workout_recovery, name="recovery"),
    path(
        "<int:pk>/exercices/<int:item_pk>/rafraichir/",
        views.workout_exercise_refresh,
        name="exercise_refresh",
    ),
    path(
        "<int:pk>/exercices/<int:item_pk>/materiel-absent/",
        views.workout_exercise_unavailable,
        name="exercise_unavailable",
    ),
    path("<int:pk>/executee/", views.workout_performed, name="performed"),
    path("<int:pk>/favori/", views.workout_toggle_favorite, name="toggle_favorite"),
    path("<int:pk>/note/", views.workout_rate, name="rate"),
    path("<int:pk>/supprimer/", views.workout_delete, name="delete"),
]
