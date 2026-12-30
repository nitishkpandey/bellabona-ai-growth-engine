"""Local settings of the private CRM. Only public_settings.py may be hosted."""

import os
import secrets
import tempfile
from contextlib import suppress
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CAMPAIGNS_DIR = BASE_DIR.parent / "campaigns"
TEST_DATA_DIR = BASE_DIR / "tests" / "data"
VAR_DIR = Path(os.environ.get("BACKEND_VAR") or BASE_DIR / "var")
VAR_DIR.mkdir(exist_ok=True)
VAR_DIR.chmod(0o700)  # Holds the database, the secret key and exports.


def _secret_key() -> str:
    """Use the environment, or create a private key file on first start."""
    if key := os.environ.get("BACKEND_SECRET_KEY"):
        return key
    path = VAR_DIR / "secret_key"
    if not path.exists():
        # Written in full under another name first, so nobody can read half a key.
        descriptor, draft = tempfile.mkstemp(dir=VAR_DIR, prefix="secret_key.")
        try:
            with os.fdopen(descriptor, "w") as handle:
                handle.write(secrets.token_urlsafe(50))
            with suppress(FileExistsError):  # Another process was first: use its key.
                os.link(draft, path)
        finally:
            os.unlink(draft)
    return path.read_text().strip()


SECRET_KEY = _secret_key()
# On by default so runserver serves the admin styles. Only ever bind the server to 127.0.0.1.
DEBUG = os.environ.get("BACKEND_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "config.admin.OverviewConfig",  # django.contrib.admin with the overview as start page.
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "crm",
    "outreach",
    "inbound",
    "discovery",
    "creative",
    "planning",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "crm.language.LanguageMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "config" / "templates"],  # The navigation of all admin pages.
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "inbound.context.hosting",
            ],
        },
    }
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("BACKEND_DB", VAR_DIR / "crm.sqlite3"),
        "OPTIONS": {
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
            # Deleted names are overwritten in the file, not only forgotten.
            "init_command": "PRAGMA journal_mode=WAL;PRAGMA secure_delete=ON;",
        },
    }
}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Berlin"
USE_TZ = True

# Outreach: how many days a dated signal stays a reason to write. These are assumptions, not
# from the brief. A campaign can override them: outreach -> signal_max_age_days.
SIGNAL_MAX_AGE_DAYS = {"office_or_hr_vacancy": 60, "office_opening_or_move": 180}

# Simulated voice call. Everything runs on this computer: the speech tools live in their own
# environment, and the language model must be on a loopback address.
_SPEECH = Path(os.environ.get("VOICE_HOME", BASE_DIR.parent / "local"))
VOICE = {
    "python": _SPEECH / ".venv" / "bin" / "python",
    "listen_model": _SPEECH / "models" / "ggml-small.bin",
    "speak_model": _SPEECH / "models" / "thorsten.onnx",  # German.
    "mac_say": Path("/usr/bin/say"),  # English, with a voice that comes with macOS.
    "mac_voice": os.environ.get("VOICE_ENGLISH", "Samantha"),
    "model_url": os.environ.get("VOICE_MODEL_URL", "http://127.0.0.1:11567"),
    "model_timeout_s": 8,
    "model_load_timeout_s": 90,  # Only for prepare_voice, before a call starts.
    "speech_timeout_s": 30,
}
# The request form. public_settings.py replaces the address and the hosting.
VISITOR_ADDRESS = "REMOTE_ADDR"  # Where a request carries the visitor's address.
# Whose city and button the page shows. Only needed if the database has several campaigns.
FORM_CAMPAIGN = os.environ.get("FORM_CAMPAIGN", "").strip()
# How long the private CRM keeps the requests it collected. The hosted page has its own setting.
LEAD_KEEP_DAYS = int(os.environ.get("LEAD_KEEP_DAYS", "14"))
HOSTING = None  # Who runs the public page, and how long it keeps requests.
# The ads of a new database: brief and folder below var/creatives.
LAUNCH_ADS = {"launch.json": "launch-1", "launch.en.json": "launch-1-en"}
# Where ./dev serves the lunch calculator. Empty without it, and then the CRM shows no link.
FORM_URL = os.environ.get("FORM_URL", "").strip()
STATIC_URL = "static/"
STATICFILES_DIRS = [("fonts", BASE_DIR / "creative" / "assets")]
# The built dashboard. Without it, the admin's start page is the overview.
DASHBOARD_DIST = Path(
    os.environ.get("DASHBOARD_DIST", BASE_DIR.parent / "frontend/apps/dashboard/dist")
)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Mail is discarded. Nothing in this project sends messages.
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"

# What the engines did, on the terminal. A scheduled run sends it to a file.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"line": {"format": "{asctime} {levelname} {message}", "style": "{"}},
    "handlers": {"terminal": {"class": "logging.StreamHandler", "formatter": "line"}},
    "loggers": {
        name: {"handlers": ["terminal"], "level": "INFO"} for name in ("engines", "outreach")
    },
}
