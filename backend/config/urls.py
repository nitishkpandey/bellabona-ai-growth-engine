from django.contrib import admin
from django.urls import path

from app import dashboard
from app.api.v1 import campaign_settings, campaigns, creatives, inbound, leads, outreach, voice

# Everything here needs a staff login. The public calculator has its own routes, inbound/urls.py.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/overview/", campaigns.overview, name="api-overview"),
    path(
        "api/v1/campaigns/<int:campaign>/", campaign_settings.campaign_settings, name="api-campaign"
    ),
    path(
        "api/v1/campaigns/<int:campaign>/save/",
        campaign_settings.save_campaign,
        name="api-campaign-save",
    ),
    path("api/v1/contacts/<int:contact>/erase/", leads.erase_contact, name="api-contact-erase"),
    path("api/v1/leads/", leads.runs, name="api-leads"),
    path("api/v1/leads/<uuid:run>/", leads.run_detail, name="api-run"),
    path("api/v1/leads/<uuid:run>/export/", leads.export, name="api-run-export"),
    path("api/v1/leads/<uuid:run>/<int:result>/", leads.employer, name="api-employer"),
    path("api/v1/outreach/", outreach.drafts, name="api-outreach"),
    path("api/v1/outreach/<int:draft>/", outreach.draft_detail, name="api-draft"),
    path("api/v1/outreach/<int:draft>/text/", outreach.change_text, name="api-draft-text"),
    path("api/v1/outreach/<int:draft>/review/", outreach.review, name="api-draft-review"),
    path("api/v1/voice/", voice.calls, name="api-voice"),
    path("api/v1/creatives/", creatives.creatives, name="api-creatives"),
    path("api/v1/creatives/<int:creative>/", creatives.creative_detail, name="api-creative"),
    path("api/v1/creatives/<int:creative>/release/", creatives.release, name="api-release"),
    path("api/v1/inbound/", inbound.requests, name="api-inbound"),
    path("api/v1/inbound/<int:lead>/delete/", inbound.delete_request, name="api-lead-delete"),
    path("api/v1/inbound/tasks/<int:task>/", inbound.follow_up, name="api-follow-up"),
    path("dashboard/", dashboard.page, name="dashboard"),
    path("dashboard/campaign/<int:campaign>/", dashboard.page, name="dashboard-campaign"),
    path("dashboard/leads/", dashboard.page, name="dashboard-leads"),
    path("dashboard/leads/<uuid:run>/", dashboard.page, name="dashboard-run"),
    path("dashboard/leads/<uuid:run>/<int:result>/", dashboard.page, name="dashboard-employer"),
    path("dashboard/outreach/", dashboard.page, name="dashboard-outreach"),
    path("dashboard/outreach/<int:draft>/", dashboard.page, name="dashboard-draft"),
    path("dashboard/voice/", dashboard.page, name="dashboard-voice"),
    path("dashboard/creatives/", dashboard.page, name="dashboard-creatives"),
    path("dashboard/creatives/<int:creative>/", dashboard.page, name="dashboard-creative"),
    path("dashboard/inbound/", dashboard.page, name="dashboard-inbound"),
    path("dashboard/assets/<str:name>", dashboard.asset, name="dashboard-asset"),
]
