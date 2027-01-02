"""Rutas del receptor de respaldos."""
from django.urls import path

from respaldos import views

urlpatterns = [
    path("recibir/", views.recibir, name="recibir"),
    path("health/", views.health, name="health"),
    path("catalogo/", views.catalogo, name="catalogo"),
    path("estado/", views.estado, name="estado"),
    path("ultima/", views.ultima, name="ultima"),
]
