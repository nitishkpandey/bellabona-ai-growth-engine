"""Routes of the separate form site. It has no admin and no way to read records."""

from django.urls import path

from . import views

# Read by crm/language.py. The numbers in an address are written in its language, so it stays.
FIRST_LANGUAGE = "de"
KEEPS_LANGUAGE_IN_ADDRESS = True

urlpatterns = [
    path("", views.request_form, name="inbound-form"),
    path("bericht/", views.report, name="inbound-report"),
    path("schrift/<str:name>", views.font, name="inbound-font"),
    path("health/", views.health, name="inbound-health"),
    path("danke/", views.thanks, name="inbound-thanks"),
]
