"""Rules for every answer of the public pages, including error pages."""

import secrets

from django.conf import settings
from django.http import HttpResponse

POLICY = (
    "default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
    "font-src 'self'; img-src data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


class PublicPageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        length = request.META.get("CONTENT_LENGTH") or "0"
        # Django's own limit leaves out uploaded files.
        if not length.isdigit() or int(length) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            response = HttpResponse("Request too large", status=413, content_type="text/plain")
        else:
            response = self.get_response(request)
        response["Content-Security-Policy"] = POLICY.format(nonce=request.csp_nonce)
        return response
