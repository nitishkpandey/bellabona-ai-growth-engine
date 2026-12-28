"""Website access rules. Time, network and DNS are fakes, so nothing real is contacted."""

import contextlib
import itertools

import pytest

from integrations.scraping.web import Fetcher, Reply, Skipped, TransientError

LIMITS = {
    "domains": 3,
    "per_domain": 1,
    "delay_s": [3, 5],
    "timeout_s": 20,
    "max_retries": 2,
    "cache_hours_if_allowed": 24,
}
OPEN = Reply(404, {}, b"")


class Web:
    """Replies are consumed in order per URL; the last one repeats."""

    def __init__(self, pages):
        self.pages = {url: list(r) if isinstance(r, list) else [r] for url, r in pages.items()}
        self.calls, self.now, self.sleeps, self.addresses = [], 1_000_000.0, [], []

    def send(self, url, timeout, address=None):
        self.addresses.append(address)
        self.calls.append((url, self.now, timeout))
        queue = self.pages.get(url, [OPEN])
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def visits(self, url):
        return sum(call[0] == url for call in self.calls)


def html(text="<p>Hallo</p>", status=200, **headers):
    return Reply(status, {"content-type": "text/html; charset=utf-8", **headers}, text.encode())


@pytest.fixture
def build(tmp_path):
    def make(pages, address="93.184.216.34"):
        web = Web(pages)
        fetcher = Fetcher(
            LIMITS,
            tmp_path / "cache",
            send=web.send,
            sleep=web.sleep,
            clock=lambda: web.now,
            resolve=lambda host: [address],
        )
        return web, fetcher

    return make


URL = "https://a.example/x"


def test_requests_to_one_domain_are_spaced(build):
    web, fetcher = build({URL: html(), "https://a.example/y": html()})
    fetcher.get(URL)
    fetcher.get("https://a.example/y")
    times = [call[1] for call in web.calls]
    assert len(times) == 3  # robots.txt first, then two pages
    assert all(3 <= b - a <= 5 for a, b in itertools.pairwise(times))
    assert {call[2] for call in web.calls} == {20}


def test_robots_rule_is_obeyed(build):
    robots = Reply(200, {}, b"User-agent: *\nDisallow: /x")
    web, fetcher = build({"https://a.example/robots.txt": robots, URL: html()})
    with pytest.raises(Skipped, match="robots"):
        fetcher.get(URL)
    assert web.visits(URL) == 0


@pytest.mark.parametrize("reply", [Reply(403, {}, b""), Reply(503, {}, b""), TransientError("t")])
def test_unreadable_robots_means_no_access(reply, build):
    web, fetcher = build({"https://a.example/robots.txt": reply, URL: html()})
    with pytest.raises(Skipped):
        fetcher.get(URL)
    assert web.visits(URL) == 0


def test_longer_crawl_delay_wins(build):
    robots = Reply(200, {}, b"User-agent: *\nCrawl-delay: 11")
    web, fetcher = build({"https://a.example/robots.txt": robots, URL: html()})
    fetcher.get(URL)
    assert web.calls[1][1] - web.calls[0][1] >= 11


def test_403_stops_the_whole_domain(build):
    web, fetcher = build({URL: Reply(403, {}, b""), "https://a.example/y": html()})
    with pytest.raises(Skipped, match="403"):
        fetcher.get(URL)
    with pytest.raises(Skipped, match="403"):
        fetcher.get("https://a.example/y")
    assert web.visits(URL) == 1
    assert web.visits("https://a.example/y") == 0


def test_429_honours_retry_after(build):
    web, fetcher = build({URL: [Reply(429, {"retry-after": "30"}, b""), html()]})
    assert fetcher.get(URL).text == "<p>Hallo</p>"
    first, second = [c[1] for c in web.calls if c[0] == URL]
    assert second - first >= 30


def test_429_without_retry_after_backs_off_increasingly_then_gives_up(build):
    web, fetcher = build({URL: Reply(429, {}, b"")})
    with pytest.raises(Skipped, match="429"):
        fetcher.get(URL)
    times = [c[1] for c in web.calls if c[0] == URL]
    assert len(times) == 3  # one try and two retries
    assert times[2] - times[1] > times[1] - times[0]


def test_429_with_a_long_wait_defers_the_domain(build):
    web, fetcher = build({URL: Reply(429, {"retry-after": "3600"}, b"")})
    with pytest.raises(Skipped, match="deferred"):
        fetcher.get(URL)
    assert web.visits(URL) == 1
    assert max(web.sleeps) < 60


@pytest.mark.parametrize("failure", [TransientError("timeout"), Reply(502, {}, b"")])
def test_transient_failures_retry_at_most_twice(failure, build):
    web, fetcher = build({URL: failure})
    with pytest.raises(Skipped):
        fetcher.get(URL)
    assert web.visits(URL) == 3


def test_transient_failure_can_recover(build):
    _, fetcher = build({URL: [TransientError("timeout"), html()]})
    assert fetcher.get(URL).status == 200


def test_success_is_cached_for_24_hours(build):
    web, fetcher = build({URL: html()})
    fetcher.get(URL)
    web.now += 23 * 3600
    cached = fetcher.get(URL)
    assert (cached.from_cache, web.visits(URL)) == (True, 1)
    web.now += 2 * 3600
    assert fetcher.get(URL).from_cache is False
    assert web.visits(URL) == 2


def test_no_store_and_failures_are_not_cached(build):
    web, fetcher = build({URL: html(**{"cache-control": "no-store"}), "https://a.example/n": OPEN})
    for url in (URL, "https://a.example/n"):
        for _ in range(2):
            with contextlib.suppress(Skipped):
                fetcher.get(url)
        assert web.visits(url) == 2


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1"])
def test_private_addresses_are_refused(address, build):
    web, fetcher = build({URL: html()}, address=address)
    with pytest.raises(Skipped, match="public"):
        fetcher.get(URL)
    assert web.calls == []


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://a.example/", "https://a.example:8443/", "https://u:p@a.example/"],
)
def test_unusual_urls_are_refused(url, build):
    web, fetcher = build({})
    with pytest.raises(Skipped):
        fetcher.get(url)
    assert web.calls == []


def test_redirect_target_gets_the_same_checks(build):
    robots = Reply(200, {}, b"User-agent: *\nDisallow: /")
    web, fetcher = build(
        {
            URL: Reply(301, {"location": "https://b.example/"}, b""),
            "https://b.example/robots.txt": robots,
            "https://b.example/": html(),
        }
    )
    with pytest.raises(Skipped, match="robots"):
        fetcher.get(URL)
    assert web.visits("https://b.example/") == 0


def test_redirect_loop_ends(build):
    web, fetcher = build({URL: Reply(302, {"location": URL}, b"")})
    with pytest.raises(Skipped, match="redirect"):
        fetcher.get(URL)
    assert web.visits(URL) <= 6


def test_reserved_and_non_html_content_is_refused(build):
    _, fetcher = build(
        {
            URL: html(**{"tdm-reservation": "1"}),
            "https://b.example/": Reply(200, {"content-type": "application/pdf"}, b"%PDF"),
        }
    )
    with pytest.raises(Skipped, match="reserved"):
        fetcher.get(URL)
    with pytest.raises(Skipped, match="HTML"):
        fetcher.get("https://b.example/")


def test_redirected_robots_file_is_followed(build):
    web, fetcher = build(
        {
            "https://a.example/robots.txt": Reply(
                301, {"location": "https://www.a.example/r"}, b""
            ),
            "https://www.a.example/r": Reply(200, {}, b"User-agent: *\nDisallow: /x"),
            URL: html(),
        }
    )
    with pytest.raises(Skipped, match="robots"):
        fetcher.get(URL)
    assert web.visits(URL) == 0


def test_subdomains_share_one_pace_and_one_block(build):
    web, fetcher = build({URL: html(), "https://www.a.example/": Reply(403, {}, b"")})
    fetcher.get(URL)
    with pytest.raises(Skipped):
        fetcher.get("https://www.a.example/")
    assert all(b[1] - a[1] >= 3 for a, b in itertools.pairwise(web.calls))
    with pytest.raises(Skipped, match="403"):
        fetcher.get("https://a.example/new")


@pytest.mark.parametrize(
    "target",
    [
        "https://www.linkedin.com/company/x",
        "https://www.arbeitsagentur.de/jobsuche/",
        "https://rest.arbeitsagentur.de/jobboerse/",
        "https://web.archive.org/web/2015/http://a.example/",
        "https://nominatim.openstreetmap.org/search",
    ],
)
def test_excluded_hosts_are_never_contacted_even_through_a_redirect(target, build):
    web, fetcher = build({URL: Reply(302, {"location": target}, b""), target: html()})
    for start in (target, URL):
        with pytest.raises(Skipped, match="excluded"):
            fetcher.get(start)
    assert not [c for c in web.calls if "a.example" not in c[0] or c[0] == target]
