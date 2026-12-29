"""The request form on a public server. Refuses to start until everything below is set.

It has its own database with leads and campaign settings only. Researched companies, contacts,
drafts, calls and the admin stay in the private CRM on your computer.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .form_settings import *  # noqa: F403

REQUIRED = {
    "BACKEND_SECRET_KEY": "a random text of at least 50 characters",
    "BACKEND_ALLOWED_HOSTS": "host names without https://, separated by commas",
    "BACKEND_DB": "full path of the database file on persistent storage",
    "BACKEND_VISITOR_HEADER": "header in which the provider sends the visitor's address",
    "PUBLIC_OPERATOR": "who is responsible for the page, shown in the privacy notice",
    "PUBLIC_CONTACT": "how to reach them, shown in the privacy notice",
    "PUBLIC_PROVIDER": "hosting provider and region, shown in the privacy notice",
    "PUBLIC_KEEP_DAYS": "days after which a request is deleted, 1 to 365",
}
_given = {name: os.environ.get(name, "").strip() for name in REQUIRED}
_problems = [f"{name}: {meaning}" for name, meaning in REQUIRED.items() if not _given[name]]


def _expect(name: str, fine: bool) -> None:
    if _given[name] and not fine:
        _problems.append(f"{name} is not usable. Expected: {REQUIRED[name]}")


_key, _db = _given["BACKEND_SECRET_KEY"], Path(_given["BACKEND_DB"])
_hosts = [host.strip() for host in _given["BACKEND_ALLOWED_HOSTS"].split(",") if host.strip()]
_header = _given["BACKEND_VISITOR_HEADER"].upper().replace("-", "_")
_days = _given["PUBLIC_KEEP_DAYS"]
_expect("BACKEND_SECRET_KEY", len(_key) >= 50 and len(set(_key)) >= 5)
_expect(
    "BACKEND_ALLOWED_HOSTS",
    bool(_hosts) and not any(set(h) & set("*/: ") or h[0] == "." for h in _hosts),
)
# A missing folder means the disk is not attached. The file would vanish with the next restart.
_expect("BACKEND_DB", _db.is_absolute() and _db.parent.is_dir())
# Visitors can write their own entries into X-Forwarded-For, so it cannot tell them apart.
_expect("BACKEND_VISITOR_HEADER", _header != "X_FORWARDED_FOR")
_expect("PUBLIC_KEEP_DAYS", _days.isascii() and _days.isdigit() and 1 <= int(_days) <= 365)
if _problems:
    raise ImproperlyConfigured("The public site cannot start:\n- " + "\n- ".join(_problems))

SECRET_KEY = _key
ALLOWED_HOSTS = _hosts
CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in _hosts]
DATABASES["default"]["NAME"] = _db  # noqa: F405
# Overwrites deleted requests in the file instead of only forgetting them.
DATABASES["default"]["OPTIONS"]["init_command"] += "PRAGMA secure_delete=ON;"  # noqa: F405
VISITOR_ADDRESS = f"HTTP_{_header}"
HOSTING = {
    "operator": _given["PUBLIC_OPERATOR"],
    "contact": _given["PUBLIC_CONTACT"],
    "provider": _given["PUBLIC_PROVIDER"],
    "keep_days": int(_days),
}

# No accounts, sessions or admin. crm is needed for the campaign's city and button text.
INSTALLED_APPS = ["crm", "inbound"]
MIDDLEWARE = [
    "inbound.middleware.PublicPageMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "crm.language.LanguageMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "inbound.context.hosting",
            ],
        },
    }
]

# The provider ends HTTPS and must set this header itself on every request.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/$"]  # The provider's own check may come without HTTPS.
SECURE_HSTS_SECONDS = 30 * 24 * 3600
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
DATA_UPLOAD_MAX_MEMORY_SIZE = 20_000
DATA_UPLOAD_MAX_NUMBER_FIELDS = 30

# Counts requests per visitor. Large enough that nobody can push out other visitors' counts.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 10_000},
    }
}

# Errors go to the provider's log. No line contains form entries, addresses or link parameters.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "inbound": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "engines": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
