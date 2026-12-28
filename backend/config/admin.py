"""The CRM's start page: one overview of all four engines above the usual list of tables."""

from django.contrib import admin
from django.contrib.admin.apps import AdminConfig
from django.urls import path


class OverviewSite(admin.AdminSite):
    site_header = "Growth engine CRM (simulation only)"
    site_title = "Growth engine CRM"
    index_template = "planning/overview.html"
    enable_nav_sidebar = False  # Every page has the six sections instead. The start page has all.

    def index(self, request, extra_context=None):
        from planning.overview import overview  # Needs the models, which load after this module.

        context = {"overview": overview(request.user), **(extra_context or {})}
        return super().index(request, context)

    def get_urls(self):
        from planning import views  # Needs the models too.

        return [
            path(
                "campaign/<int:pk>/refresh/",
                self.admin_view(views.refresh_campaign),
                name="campaign_refresh",
            ),
            path(
                "campaign/<int:pk>/launch-plan/",
                self.admin_view(views.launch_plan),
                name="campaign_launch_plan",
            ),
        ] + super().get_urls()


class OverviewConfig(AdminConfig):
    default_site = "config.admin.OverviewSite"
