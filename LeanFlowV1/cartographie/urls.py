from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.projets, name="projets"),
    path("connexion/", views.ConnexionView.as_view(), name="connexion"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="deconnexion"),
    path("inscription/", views.inscription, name="inscription"),
    path("parametres/", views.parametres, name="parametres"),
    path("cartes/<uuid:pk>/", views.editeur, name="carte"),
    path("cartes/<uuid:pk>/relancer/", views.relancer, name="relancer"),
    path("cartes/<uuid:pk>/supprimer/", views.supprimer, name="supprimer"),
    path("api/cartes/", views.api_etats, name="api_etats"),
    path("api/cartes/<uuid:pk>/", views.api_carte, name="api_carte"),
]
