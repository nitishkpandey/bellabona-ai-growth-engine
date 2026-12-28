from django.conf import settings


def hosting(request) -> dict:
    """Lets every page say truthfully where entries go."""
    return {"hosting": settings.HOSTING}
