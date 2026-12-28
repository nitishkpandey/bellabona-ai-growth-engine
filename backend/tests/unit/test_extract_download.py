"""The one-time regional download, with the provider replaced by a fake."""

import hashlib
import io
import json
from types import SimpleNamespace

import pytest

from integrations.search import openstreetmap as osm

PAGE = "https://download.geofabrik.de/europe/germany/bayern/mittelfranken.html"
DATA = b'<osm version="0.6"></osm>'


class Server:
    calls = []
    md5 = hashlib.md5(DATA, usedforsecurity=False).hexdigest()

    def __init__(self, url):
        pass

    def set_request_parameter(self, name, value):
        pass

    def make_request(self, url):
        return url

    def open_url(self, url):
        self.calls.append(url)
        reply = SimpleNamespace(
            raise_for_status=lambda: None,
            url=url.replace("latest", "261226"),
            headers={},
            raw=io.BytesIO(DATA),
            text=f"{self.md5}  file",
        )

        class Context:
            def __enter__(self):
                return reply

            def __exit__(self, *args):
                return False

        return Context()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(osm, "ReplicationServer", Server)
    monkeypatch.setattr(osm, "_data_date", lambda path: "2026-12-26")
    monkeypatch.setattr(Server, "calls", [])
    return Server


def test_download_happens_once_and_records_its_source(server, tmp_path):
    path = osm.fetch_extract(PAGE, tmp_path)
    assert path.read_bytes() == DATA
    assert osm.read_source(path)["url"].endswith("mittelfranken-261226.osm.pbf")
    assert len(server.calls) == 2
    assert osm.fetch_extract(PAGE, tmp_path) == path
    assert len(server.calls) == 2


def test_damaged_download_is_discarded(server, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "md5", "0" * 32)
    with pytest.raises(osm.SourceProblem, match="checksum"):
        osm.fetch_extract(PAGE, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_other_hosts_and_incomplete_source_records_are_refused(server, tmp_path):
    with pytest.raises(osm.SourceProblem):
        osm.fetch_extract("https://evil.example/x.html", tmp_path)
    assert server.calls == []
    path = tmp_path / "x.osm"
    path.write_bytes(DATA)
    path.with_name("x.osm.source.json").write_text(json.dumps({"provider": "x"}))
    with pytest.raises(osm.SourceProblem, match="licence"):
        osm.read_source(path)
