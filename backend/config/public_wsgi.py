"""Entry point for the production server. See deploy/start.sh."""

import os

from django.core.wsgi import get_wsgi_application

os.environ["DJANGO_SETTINGS_MODULE"] = "config.public_settings"
application = get_wsgi_application()
