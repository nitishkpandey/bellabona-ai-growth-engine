"""Unusable files, rows, addresses and settings end with one readable message, never a crash."""

import json

import pytest
from django.core.management import CommandError

from discovery.models import DiscoveryRun
from integrations.scraping.web import Fetcher, Reply, Skipped
from tests.regression.test_research_shortlist import places  # noqa: F401

TARGETS = "company,industry,website,address,city,address_source\n"
SOURCES = "employer_id,url,source_type,found_by\n"
SITE = "site_id,field,value,scope,source_url,excerpt,event_date,checked_on,method\n"
NOT_CSV = {"binary": b"\xff\xfe\x00", "nul": b"a,b\n\x00,1\n", "huge": b"a\n" + b"x" * 200_000}
NOT_SETTINGS = {
    "list": "[]",
    "text": '"x"',
    "number": "5",
    "broken": "{",
    "empty": "",
    "bin": "\x00",
}


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def refused(run_command, tmp_path):
    """Run a command with one file and return the message it ends with."""

    def call(command, data, *args, **options):
        path = tmp_path / "input"
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        with pytest.raises(CommandError) as error:
            run_command(command, str(path), *args, **options)
        assert str(error.value)
        return str(error.value)

    return call


@pytest.mark.parametrize("data", NOT_CSV.values(), ids=NOT_CSV)
@pytest.mark.parametrize(
    ("command", "options"),
    [
        ("rank_research", {"folder": "out"}),
        ("check_sources", {"folder": "out"}),
        ("enrich_targets", {"folder": "out"}),
        ("import_sites", {}),
    ],
)
def test_a_file_that_is_no_table(campaign, refused, command, options, data):
    refused(command, data, **options)


@pytest.mark.parametrize("data", NOT_SETTINGS.values(), ids=NOT_SETTINGS)
def test_a_file_that_is_no_settings(campaign, refused, run_command, tmp_path, data):
    refused("import_campaign", data)
    refused("import_development", data)
    facts, criteria = tmp_path / "facts.csv", tmp_path / "criteria.json"
    facts.write_text(SITE)
    criteria.write_text(data)
    with pytest.raises(CommandError):
        run_command("rank_research", str(facts), criteria=str(criteria), folder="out")


@pytest.mark.parametrize("name", ["offer", "weights", "industries", "source_limits", "outreach"])
@pytest.mark.parametrize("value", [None, 5, "x", [], {}])
def test_a_campaign_with_an_unusable_part(config, db, run_command, tmp_path, name, value):
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps({**config, name: value}))
    try:
        run_command("import_campaign", str(path))
    except CommandError as error:
        assert str(error)


@pytest.mark.parametrize("name", ["source_limits", "outreach"])
def test_a_campaign_without_a_later_part(campaign, refused, run_command, places, name):  # noqa: F811
    places("target-a")
    campaign.later_settings.pop(name)
    campaign.save()
    if name == "source_limits":
        message = refused("check_sources", SOURCES + "target-a,https://a.example/,press,x\n",
                          folder="out")  # fmt: skip
        assert "source_limits" in message
        run = DiscoveryRun.objects.get()
        run.sample = {"seed": 1, "population": 1, "ids": ["target-a"]}
        run.save()
        with pytest.raises(CommandError, match="source_limits"):
            run_command("audit_sample")


def test_short_and_long_rows(campaign, refused, places):  # noqa: F811
    places("target-a")
    assert "Row 1" in refused("rank_research", SITE + "target-a\n", folder="o1")
    assert "Row 1" in refused("rank_research", SITE + "target-a" + "," * 12 + "x\n", folder="o2")
    assert "Row 1" in refused("enrich_targets", TARGETS + "Only a name\n", folder="o3")
    assert "Row 1" in refused("check_sources", SOURCES + "target-a\n", folder="o4")


@pytest.mark.parametrize(
    "url",
    ["https://[x", "http://a:b/", "https://a.example:99999/", "https://" + "a" * 70 + ".de/",
     "https://\u2100.example/", "javascript:alert(1)", "//", "https://..", "http://%zz/"],
)  # fmt: skip
def test_a_bad_address_is_skipped(
    campaign, run_command, places, tmp_path, url, monkeypatch  # noqa: F811
):  # fmt: skip
    def unknown(*args, **kwargs):
        raise OSError("no such host")

    monkeypatch.setattr("socket.getaddrinfo", unknown)
    places("target-a")
    path = tmp_path / "sources.csv"
    path.write_text(SOURCES + f'target-a,"{url}",press,x\n')
    assert "Pages read: 0 of 1" in run_command("check_sources", str(path), folder="out")


@pytest.mark.parametrize("location", ["https://[x", "http://a:b/", "https://a.example:99999/"])
def test_a_redirect_to_a_bad_address_is_skipped(campaign, tmp_path, location):
    def send(url, timeout, address):
        if url.endswith("robots.txt"):
            return Reply(404, {}, b"")
        return Reply(302, {"location": location}, b"")

    limits = campaign.later_settings["source_limits"]
    fetcher = Fetcher(limits, tmp_path / "cache", send=send, sleep=lambda s: None,
                      resolve=lambda host: ["93.184.216.34"])  # fmt: skip
    with pytest.raises(Skipped):
        fetcher.get("https://alpha.example/")


@pytest.mark.parametrize("broken", ["", '{"url": "https://alpha', "[]", "{}"])
def test_a_half_written_cache_file_is_read_again(campaign, tmp_path, broken):
    page = Reply(200, {"content-type": "text/html"}, b"<p>Hallo</p>")

    def fetcher():
        return Fetcher(
            campaign.later_settings["source_limits"],
            tmp_path / "cache",
            send=lambda url, *_: Reply(404, {}, b"") if "robots" in url else page,
            sleep=lambda s: None,
            resolve=lambda host: ["93.184.216.34"],
        )

    first = fetcher()
    first.get("https://alpha.example/")
    (file,) = (tmp_path / "cache").iterdir()
    file.write_text(broken)
    assert first.get("https://alpha.example/").text == "<p>Hallo</p>"
    file.write_text(broken)
    assert fetcher().get("https://alpha.example/").text == "<p>Hallo</p>"
    assert fetcher().get("https://alpha.example/").from_cache


def test_an_interrupted_write_leaves_no_broken_cache_file(campaign, tmp_path, monkeypatch):
    from pathlib import Path

    def stop(self, target):
        raise KeyboardInterrupt

    fetcher = Fetcher(
        campaign.later_settings["source_limits"],
        tmp_path / "cache",
        send=lambda url, *_: Reply(404, {}, b"") if "robots" in url
        else Reply(200, {"content-type": "text/html"}, b"x"),
        sleep=lambda s: None,
        resolve=lambda host: ["93.184.216.34"],
    )  # fmt: skip
    monkeypatch.setattr(Path, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        fetcher.get("https://alpha.example/")
    assert not list((tmp_path / "cache").glob("*.json"))
