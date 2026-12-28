"""How many new requests one visitor may send. Addresses are never written to disk or logged."""

import ipaddress
import logging

from django.conf import settings
from django.core.cache import cache
from django.utils.crypto import salted_hmac

logger = logging.getLogger(__name__)
HOUR = 3600


def visitor_key(request) -> str:
    """A keyed hash of the address. IPv6 homes and offices often own a whole /56 network."""
    for source in (settings.VISITOR_ADDRESS, "REMOTE_ADDR"):
        try:
            address = ipaddress.ip_address(request.META.get(source, "").strip())
        except ValueError:
            # Everyone behind the same proxy would now share one limit.
            logger.warning("%s holds no visitor address. Check the hosting settings.", source)
            continue
        if isinstance(address, ipaddress.IPv6Address):
            address = address.ipv4_mapped or ipaddress.ip_network((int(address), 56), strict=False)
        return salted_hmac("inbound.visitor", str(address)).hexdigest()
    return "unknown"


def count_request(request, limit: int) -> bool:
    """Count one new request and tell whether it is still within the limit.

    The count lives in the memory of one process, which is why the site runs as one process.
    """
    key = f"inbound-requests-{visitor_key(request)}"
    if cache.add(key, 1, HOUR):
        return limit >= 1
    try:
        return cache.incr(key) <= limit
    except ValueError:  # The hour ended between the two lines.
        cache.set(key, 1, HOUR)
        return limit >= 1
