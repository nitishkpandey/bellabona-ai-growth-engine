from django.contrib import admin
from django.urls import path

from app import dashboard
from app.api.v1 import campaigns, leads

# Everything here needs a staff login. The public calculator has its own routes, inbound/urls.py.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/overview/", campaigns.overview, name="api-overview"),
    path("api/v1/leads/", leads.runs, name="api-leads"),
    path("api/v1/leads/<uuid:run>/", leads.run_detail, name="api-run"),
    path("api/v1/leads/<uuid:run>/<int:result>/", leads.employer, name="api-employer"),
    path("dashboard/", dashboard.page, name="dashboard"),
    path("dashboard/leads/", dashboard.page, name="dashboard-leads"),
    path("dashboard/leads/<uuid:run>/", dashboard.page, name="dashboard-run"),
    path("dashboard/leads/<uuid:run>/<int:result>/", dashboard.page, name="dashboard-employer"),
    path("dashboard/assets/<str:name>", dashboard.asset, name="dashboard-asset"),
]
