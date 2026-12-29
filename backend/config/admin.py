"""The CRM's start page: the list of tables, with an overview while no dashboard is built."""

from django.contrib import admin
from django.contrib.admin.apps import AdminConfig
from django.shortcuts import redirect
from django.urls import path, reverse

from crm.language import t, t_lazy, translate_admin_names, translate_model_names


class OverviewSite(admin.AdminSite):
    site_header = t_lazy("Growth engine CRM (simulation only)")
    site_title = t_lazy("Growth engine CRM")
    index_template = "planning/overview.html"
    enable_nav_sidebar = False  # Every page has the six sections instead. The start page has all.

    def index(self, request, extra_context=None):
        from planning.navigation import is_built  # Needs the settings.
        from planning.overview import overview  # Needs the models, which load after this module.

        if is_built():  # The dashboard is the overview, so the tables are enough here.
            context = {"title": t("All CRM tables"), **(extra_context or {})}
            response = super().index(request, context)
            response.template_name = "admin/index.html"
            return response
        context = {"overview": overview(request.user), **(extra_context or {})}
        return super().index(request, context)

    def login(self, request, extra_context=None):
        """Without another destination, signing in leads to the overview."""
        from planning.navigation import overview_url  # Needs the settings.

        response = super().login(request, extra_context)
        if response.status_code == 302 and response["Location"] == reverse("admin:index"):
            return redirect(overview_url())
        return response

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

    def ready(self):
        translate_model_names()  # Before the admin builds its forms from the models.
        super().ready()
        translate_admin_names(admin.site._registry.values())
