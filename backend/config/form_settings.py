"""The request form as its own local site, so its visitors can never reach the CRM."""

from .settings import *  # noqa: F403

ROOT_URLCONF = "inbound.urls"
MIDDLEWARE = ["inbound.middleware.PublicPageMiddleware", *MIDDLEWARE]  # noqa: F405
DEBUG = False  # Error pages would otherwise show what a visitor typed.
