from django.conf import settings

from engines.inbound_engine.lead_capture import keep_days


def hosting(request) -> dict:
    """Lets every page say truthfully where entries go."""
    return {"hosting": settings.HOSTING, "keep_days": keep_days()}
