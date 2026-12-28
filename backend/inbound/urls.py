"""Routes of the separate form site. It has no admin and no way to read records."""

from django.urls import path

from . import views

urlpatterns = [
    path("", views.request_form, name="inbound-form"),
    path("bericht/", views.report, name="inbound-report"),
    path("schrift/<str:name>", views.font, name="inbound-font"),
    path("health/", views.health, name="inbound-health"),
    path("danke/", views.thanks, name="inbound-thanks"),
]
