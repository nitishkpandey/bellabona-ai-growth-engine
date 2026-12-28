#!/bin/sh
# Starts the public business case page. Stops at the first problem, before taking requests.
set -eu
cd "$(dirname "$0")/.."
umask 077
export DJANGO_SETTINGS_MODULE=config.public_settings

.venv/bin/python manage.py check --deploy
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py import_campaign --update

# One process, because requests per visitor are counted in its memory. The access log is thrown
# away, because page addresses contain the visitor's numbers. Some providers switch it on through
# GUNICORN_CMD_ARGS, and only an option given here overrules that.
exec .venv/bin/gunicorn config.public_wsgi:application --config deploy/gunicorn_hooks.py \
  --bind "${BIND_ADDRESS:-0.0.0.0}:${PORT:-8000}" --workers 1 --threads 8 --timeout 30 \
  --max-requests 0 --limit-request-line 4094 --no-control-socket \
  --access-logfile /dev/null
