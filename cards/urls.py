from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("demo/", views.start_demo, name="start_demo"),
    path("healthz/", views.healthz, name="healthz"),
    path("guide/", views.grading_guide, name="guide"),
    path("mode/", views.set_mode, name="set_mode"),
    path("collection/", views.my_collection, name="my_collection"),
    path("collection/<int:pk>/", views.item_page, name="item"),
    path("collection/<int:pk>/remove/", views.remove_item, name="remove_item"),
    path("collection/<int:pk>/centering/", views.centering_page, name="centering"),
    path(
        "collection/<int:pk>/centering-label/",
        views.centering_label,
        name="centering_label",
    ),
    path(
        "collection/<int:pk>/centering/<str:side>/",
        views.centering_side,
        name="centering_side",
    ),
    path(
        "collection/<int:pk>/self-check/",
        views.self_check,
        name="self_check",
    ),
    path(
        "collection/<int:pk>/graded-prices/",
        views.graded_prices,
        name="graded_prices",
    ),
    path(
        "collection/<int:pk>/came-back/<uuid:visit>/",
        views.came_back,
        name="came_back",
    ),
    path(
        "collection/<int:pk>/came-back/<uuid:visit>/remove/",
        views.remove_grade,
        name="remove_grade",
    ),
    path("graded-cards/", views.graded_cards, name="graded_cards"),
    path("cards/add/", views.add_card_search, name="add_card_search"),
    path("cards/search/", views.card_search_results, name="card_search"),
    path("cards/from-photo/", views.card_from_photo, name="card_from_photo"),
    path("cards/add/<str:tcgdex_id>/", views.add_card, name="add_card"),
    path("signup/", views.SignUpView.as_view(), name="signup"),
    path("login/", LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
