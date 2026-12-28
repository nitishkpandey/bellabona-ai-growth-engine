from django.contrib import admin
from django.urls import path

from app import dashboard
from app.api.v1 import campaigns

# Everything here needs a staff login. The public calculator has its own routes, inbound/urls.py.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/overview/", campaigns.overview, name="api-overview"),
    path("dashboard/", dashboard.page, name="dashboard"),
    path("dashboard/assets/<str:name>", dashboard.asset, name="dashboard-asset"),
]
