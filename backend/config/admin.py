"""The admin site. The dashboard has replaced most of its pages, and their addresses lead there.

Without a built dashboard, the start page shows the same numbers above the list of tables.
"""

from functools import wraps

from django.contrib import admin
from django.contrib.admin.apps import AdminConfig
from django.shortcuts import redirect
from django.urls import path, reverse

from crm.language import translate_admin_names, translate_model_names


class OverviewSite(admin.AdminSite):
    site_header = "Growth Engine CRM"
    site_title = "Growth Engine CRM"
    index_template = "planning/overview.html"
    enable_nav_sidebar = False  # Every page has the six sections instead. The start page has all.

    def admin_view(self, view, cacheable=False):
        """One place for each thing: a page that the dashboard has leads there."""
        inner = super().admin_view(view, cacheable)

        @wraps(inner)
        def moved(request, *args, **kwargs):
            from planning.moved import new_address  # Needs the models.

            if self.has_permission(request) and (address := new_address(request)):
                return redirect(address)
            return inner(request, *args, **kwargs)

        return moved

    def index(self, request, extra_context=None):
        from planning.overview import overview  # Needs the models, which load after this module.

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
