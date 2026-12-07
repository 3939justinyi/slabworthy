from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="my_collection")),
    path("healthz/", views.healthz, name="healthz"),
    path("collection/", views.my_collection, name="my_collection"),
    path("collection/<int:pk>/edit/", views.edit_item, name="edit_item"),
    path("collection/<int:pk>/remove/", views.remove_item, name="remove_item"),
    path("cards/add/", views.add_card_search, name="add_card_search"),
    path("cards/search/", views.card_search_results, name="card_search"),
    path("cards/add/<str:tcgdex_id>/", views.add_card, name="add_card"),
    path("signup/", views.SignUpView.as_view(), name="signup"),
    path("login/", LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
