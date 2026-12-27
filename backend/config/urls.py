from django.contrib import admin
from django.urls import path

# The admin is the only surface. There is no public view or API.
urlpatterns = [path("admin/", admin.site.urls)]
