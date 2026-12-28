"""Read-only access to company websites, slowly and only where it is allowed.

Rules: robots.txt first, one request at a time per domain, a pause between requests, at most two
retries, a 403 ends the visit, and reserved content is not used. Addresses come from open data,
so anything that does not point to a public web server is refused.
"""

import hashlib
import ipaddress
import json
import random
import socket
import threading
import time
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

import certifi
import urllib3

from integrations.scraping.robots import Robots

AGENT = "case-study-research-bot"
HEADERS = {"User-Agent": f"{AGENT}/0.1 (read-only, low volume)", "Accept": "text/html"}
MAX_BYTES = 3_000_000
MAX_URL = 500  # The CRM stores no longer links.
MAX_WAIT = 60  # Seconds. A longer requested pause defers the domain.
MAX_REDIRECTS = 5
# Prohibited or unusable sources, whatever a link or redirect says.
EXCLUDED = {"linkedin.com", "xing.com", "facebook.com", "instagram.com", "arbeitsagentur.de"}
EXCLUDED |= {"archive.org", "openstreetmap.org", "google.com", "kununu.com"}
REDIRECTS = (301, 302, 303, 307, 308)


def _host(url: str) -> str:
    """One spelling per host: normalised, lower case, no trailing dot."""
    host = unicodedata.normalize("NFKC", urlsplit(url).hostname or "").lower().rstrip(".")
    return host if ":" in host else host.encode("idna").decode() if host else ""


def base_domain(url: str) -> str:
    return ".".join(_host(url).split(".")[-2:])


def source_limits(settings: dict) -> dict:
    """The campaign's limits for reading websites. Without all of them nothing is read."""
    limits = settings.get("source_limits")
    numbers = ("domains", "timeout_s", "max_retries", "cache_hours_if_allowed")

    def number(value) -> bool:
        return type(value) in (int, float) and value >= 0

    pause = limits.get("delay_s") if isinstance(limits, dict) else None
    if (
        not isinstance(limits, dict)
        or not isinstance(pause, list)
        or len(pause) != 2
        or not all(number(v) for v in [*pause, *(limits.get(name) for name in numbers)])
        or pause[0] > pause[1]
        or type(limits["domains"]) is not int
        or type(limits["max_retries"]) is not int
        or limits["domains"] < 1
        or limits["timeout_s"] <= 0
    ):
        raise LimitProblem(
            "The campaign's source_limits need domains, delay_s with two values, timeout_s, "
            "max_retries and cache_hours_if_allowed."
        )
    return limits


def clean_url(url: str) -> str:
    """Return the address in the encoded form used for requests, the cache and evidence."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise Skipped("Not a web address")
        if parts.port not in (None, 80, 443) or parts.username or parts.password:
            raise Skipped("Unusual web address")
        host = _host(url.strip())
    except (ValueError, UnicodeError) as error:
        raise Skipped("Not a valid web address") from error
    netloc = f"{host}:{parts.port}" if parts.port else host
    keep = "%/:=&?~+!$,;'@()*[]"
    path, query = quote(parts.path or "/", safe=keep), quote(parts.query, safe=keep)
    cleaned = f"{parts.scheme}://{netloc}{path}" + (f"?{query}" if query else "")
    if len(cleaned) > MAX_URL:
        raise Skipped("Web address is too long")
    return cleaned


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _join(url: str, target: str) -> str:
    try:
        return urljoin(url, target)
    except ValueError as error:
        raise Skipped("Not a valid web address") from error


class LimitProblem(ValueError):
    """The campaign does not say how slowly websites may be read."""


class Skipped(Exception):
    """The page was not read. The message is the reason shown in the review sheet."""


class Forbidden(Skipped):
    """An address that does not want automated reading, so nothing from it may be kept."""

    def __init__(self, reason: str, url: str = ""):
        super().__init__(reason)
        self.url = url  # After a redirect this is another one than was asked for.


class TransientError(Exception):
    """A timeout or connection problem worth another try."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    text: str
    retrieved_at: float
    from_cache: bool = False


def _send(url: str, timeout: float, address: str) -> Reply:
    """One GET to the address that was checked, so a changed DNS answer cannot redirect it."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    options = {"timeout": urllib3.Timeout(connect=timeout, read=timeout), "retries": False}
    if parts.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(
            address,
            parts.port or 443,
            server_hostname=host,
            assert_hostname=host,
            cert_reqs="CERT_REQUIRED",
            ca_certs=certifi.where(),
            **options,
        )
    else:
        pool = urllib3.HTTPConnectionPool(address, parts.port or 80, **options)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    deadline, body = time.monotonic() + timeout, b""
    try:
        with pool:
            response = pool.urlopen(
                "GET",
                target,
                headers={**HEADERS, "Host": parts.netloc},
                redirect=False,
                preload_content=False,
            )
            while chunk := response.read1(65536, decode_content=True):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise Skipped("Page is too large")
                if time.monotonic() > deadline:
                    raise TransientError("Timeout while reading")
            headers = {name.lower(): value for name, value in response.headers.items()}
            return Reply(response.status, headers, body)
    except (urllib3.exceptions.HTTPError, OSError) as error:
        raise TransientError(type(error).__name__) from error


def _resolve(host: str) -> list[str]:
    addresses = {str(info[4][0]) for info in socket.getaddrinfo(host, None)}
    return sorted(addresses, key=lambda a: (":" in a, a))  # IPv4 first.


class Fetcher:
    def __init__(
        self,
        limits: dict,
        cache_dir: Path,
        *,
        send: Callable[[str, float, str], Reply] = _send,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        resolve: Callable[[str], list[str]] = _resolve,
    ):
        self.limits, self.cache_dir = limits, cache_dir
        self._send, self._sleep, self._clock, self._resolve = send, sleep, clock, resolve
        self._last: dict[str, float] = {}
        self._robots: dict[str, Robots] = {}
        self._blocked: dict[str, str] = {}
        self._locks: dict[str, threading.RLock] = defaultdict(threading.RLock)
        cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.purge_expired()

    def get(self, url: str) -> Page:
        for _ in range(MAX_REDIRECTS + 1):
            url = clean_url(url)
            self._check(url)
            with self._locks[base_domain(url)]:
                result = self._visit(url)
            if isinstance(result, Page):
                return result
            url = result
        raise Skipped("Too many redirects")

    def _check(self, url: str) -> str:
        """Refuse excluded and non-public hosts. Return the address to connect to."""
        if base_domain(url) in EXCLUDED:
            raise Skipped("Source is excluded")
        try:
            addresses = self._resolve(_host(url))
        except (OSError, UnicodeError) as error:
            raise Skipped("Host name does not resolve") from error
        if not addresses or not all(ipaddress.ip_address(a).is_global for a in addresses):
            raise Skipped("Not a public address")
        return addresses[0]

    def forget(self, urls: list[str]) -> None:
        """Remove every page of these websites, also those kept by an earlier run."""
        banned = {base_domain(url) for url in urls}
        for path in self.cache_dir.glob("*.json"):
            saved = self._load(path)
            if saved and base_domain(saved["url"]) in banned:
                path.unlink(missing_ok=True)

    def purge_expired(self) -> None:
        for path in self.cache_dir.glob("*.part"):
            if self._clock() - path.stat().st_mtime > MAX_WAIT:  # Left by an interrupted run.
                path.unlink(missing_ok=True)
        for path in self.cache_dir.glob("*.json"):
            saved = self._load(path)
            if saved and self._expired(saved):
                path.unlink(missing_ok=True)

    def _load(self, path: Path) -> dict | None:
        """A saved page. A damaged file is removed, so the page is simply read again."""
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            Page(**saved)
            base_domain(saved["url"])
            float(saved["retrieved_at"])
        except FileNotFoundError:
            return None
        except (ValueError, TypeError, KeyError):
            path.unlink(missing_ok=True)
            return None
        return saved

    def _expired(self, saved: dict) -> bool:
        age = self._clock() - saved["retrieved_at"]
        return age >= self.limits["cache_hours_if_allowed"] * 3600

    def _visit(self, url: str) -> Page | str:
        """Return the page, or the next address after a redirect. Runs under the domain lock."""
        if base_domain(url) in self._blocked:
            raise Skipped(self._blocked[base_domain(url)])
        if cached := self._read_cache(url):
            return cached
        if not self._rules(url).allows(url):
            raise Forbidden("Disallowed by robots.txt", url)
        reply = self._request(url)
        if reply.status in REDIRECTS and reply.headers.get("location"):
            return _join(url, reply.headers["location"])
        if reply.status != 200:
            raise Skipped(f"HTTP {reply.status}")
        if reply.headers.get("tdm-reservation", "").strip() == "1":
            raise Forbidden("Text and data mining is reserved", url)
        kind = reply.headers.get("content-type", "")
        if "html" not in kind:
            raise Skipped("Not an HTML page")
        charset = kind.partition("charset=")[2].split(";")[0].strip(" \"'") or "utf-8"
        try:
            text = reply.body.decode(charset, errors="replace")
        except LookupError:
            text = reply.body.decode("utf-8", errors="replace")
        page = Page(url, reply.status, text, self._clock())
        if not {"no-store", "private"} & set(
            reply.headers.get("cache-control", "").lower().replace(" ", "").split(",")
        ):
            self._write_cache(page)
        return page

    def _rules(self, page: str) -> Robots:
        origin = _origin(page)
        if origin not in self._robots:
            url = f"{origin}/robots.txt"
            reply = self._request(url)
            for _ in range(MAX_REDIRECTS):
                if reply.status not in REDIRECTS or not reply.headers.get("location"):
                    break
                url = clean_url(_join(url, reply.headers["location"]))
                lock = self._locks[base_domain(url)]
                if not lock.acquire(timeout=MAX_WAIT):  # Never wait forever for another visit.
                    raise Skipped("Domain is busy")
                try:
                    reply = self._request(url)
                finally:
                    lock.release()
            if reply.status == 200:
                self._robots[origin] = Robots(reply.body, AGENT)
            elif reply.status in (404, 410):
                self._robots[origin] = Robots(b"", AGENT)  # No rules published.
            else:
                raise self._block(page, f"robots.txt unavailable (HTTP {reply.status})")
        return self._robots[origin]

    def _block(self, url: str, reason: str) -> Skipped:
        """End the visit to this whole domain and return the error to raise."""
        self._blocked[base_domain(url)] = reason
        return Skipped(reason)

    def _pause(self, url: str) -> None:
        domain = base_domain(url)
        low, high = self.limits["delay_s"]
        gap = random.uniform(low, high)  # noqa: S311
        if rules := self._robots.get(_origin(url)):
            gap = max(gap, rules.crawl_delay)
        if gap > MAX_WAIT:
            raise Skipped("Domain deferred: its crawl delay is too long")
        if domain in self._last:
            wait = self._last[domain] + gap - self._clock()
            if wait > 0:
                self._sleep(wait)

    def _request(self, url: str) -> Reply:
        """Every request passes here: blocks, address check, pace and retries."""
        if base_domain(url) in self._blocked:
            raise Skipped(self._blocked[base_domain(url)])
        address = self._check(url)
        retries, problem = self.limits["max_retries"], ""
        for attempt in range(retries + 1):
            self._pause(url)
            backoff = 5.0 * 2**attempt
            try:
                reply = self._send(url, self.limits["timeout_s"], address)
            except TransientError as error:
                problem = str(error)
            else:
                if reply.status in (401, 403):
                    raise self._block(url, f"HTTP {reply.status}, visit stopped")
                if reply.status == 429:
                    problem = "HTTP 429"
                    backoff = self._retry_after(reply) or backoff
                    if backoff > MAX_WAIT:
                        raise self._block(url, "HTTP 429, domain deferred")
                elif reply.status >= 500:
                    problem = f"HTTP {reply.status}"
                else:
                    return reply
            finally:
                self._last[base_domain(url)] = self._clock()
            if attempt < retries:
                self._sleep(backoff)
        raise self._block(url, f"Gave up after {retries} retries: {problem}")

    def _retry_after(self, reply: Reply) -> float | None:
        value = reply.headers.get("retry-after", "").strip()
        if value.isdigit():
            return float(value)
        try:
            when = parsedate_to_datetime(value)
        except ValueError:
            return None
        when = when if when.tzinfo else when.replace(tzinfo=UTC)
        return max(0.0, when.timestamp() - self._clock())

    def _cache_file(self, url: str) -> Path:
        return self.cache_dir / f"{hashlib.sha256(url.encode()).hexdigest()}.json"

    def _read_cache(self, url: str) -> Page | None:
        path = self._cache_file(url)
        saved = self._load(path)
        if saved is None:
            return None
        if self._expired(saved):
            path.unlink(missing_ok=True)
            return None
        return Page(**saved, from_cache=True)

    def _write_cache(self, page: Page) -> None:
        saved = {"url": page.url, "status": page.status, "text": page.text}
        path = self._cache_file(page.url)
        part = path.with_suffix(f".{uuid.uuid4().hex}.part")
        part.write_text(json.dumps({**saved, "retrieved_at": page.retrieved_at}), encoding="utf-8")
        part.chmod(0o600)
        part.replace(path)  # In one step, so an interruption leaves no half page behind.
