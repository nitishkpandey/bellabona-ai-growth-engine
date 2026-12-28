"""The CRM's start page: one overview of all four engines above the usual list of tables."""

from django.contrib import admin
from django.contrib.admin.apps import AdminConfig


class OverviewSite(admin.AdminSite):
    site_header = "Growth engine CRM (simulation only)"
    site_title = "Growth engine CRM"
    index_template = "planning/overview.html"

    def index(self, request, extra_context=None):
        from planning.overview import overview  # Needs the models, which load after this module.

        context = {"overview": overview(request.user), **(extra_context or {})}
        return super().index(request, context)


class OverviewConfig(AdminConfig):
    default_site = "config.admin.OverviewSite"
