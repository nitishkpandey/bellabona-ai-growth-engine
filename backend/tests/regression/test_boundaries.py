"""Limits on what the newer packages may do. The crm package has its own stricter checks."""

import ast

import pytest
from django.conf import settings

SENDING = {"smtplib", "twilio", "imaplib", "telnetlib", "ftplib", "selenium", "playwright"}
NETWORK = {"requests", "certifi", "urllib3", "httpx", "aiohttp", "socket", "http", "osmium"}
MAY_READ_THE_WEB = {"web.py", "osm.py"}


def modules(package):
    return [p for p in (settings.BASE_DIR / package).rglob("*.py") if "migrations" not in p.parts]


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


@pytest.mark.parametrize("package", ["outreach", "inbound", "discovery"])
def test_no_sending_and_network_reads_only_in_two_modules(package):
    assert modules(package)
    for path in modules(package):
        for name in imports(path):
            root = name.split(".")[0]
            assert root not in SENDING, path
            assert not name.startswith(("django.core.mail", "urllib.request")), path
            if root in NETWORK:
                assert package == "discovery", path
                assert path.name in MAY_READ_THE_WEB, path


def test_website_reader_only_performs_get_requests():
    source = (settings.BASE_DIR / "discovery" / "web.py").read_text(encoding="utf-8")
    calls = [
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("urlopen", "request", "post", "put")
    ]
    assert calls == ["GET"]


@pytest.mark.parametrize("package", ["outreach", "inbound", "discovery"])
def test_no_campaign_value_is_hardcoded(package, config):
    banned = [config["city"], "Nuremberg", config["region"], config["persona"], "CFO", "1040"]
    for path in modules(package):
        text = path.read_text(encoding="utf-8")
        assert not [word for word in banned if word in text], path
