"""Limits on what the newer packages may do. The crm package has its own stricter checks."""

import ast

import pytest
from django.conf import settings

from core.llm import local_model

SENDING = {"smtplib", "twilio", "imaplib", "telnetlib", "ftplib", "selenium", "playwright"}
NETWORK = {"requests", "certifi", "urllib3", "httpx", "aiohttp", "socket", "http", "osmium"}
PACKAGES = [
    *("outreach", "inbound", "discovery", "creative", "planning", "engines", "core"),
    *("integrations", "app"),
]
MAY_READ_THE_WEB = {"integrations/scraping/web.py", "integrations/search/openstreetmap.py"}
# Milestone 3B: the voice simulation asks the model on this computer, see the test below.
LOCAL_MODEL = ("core", "local_model.py")


def modules(package):
    return [p for p in (settings.BASE_DIR / package).rglob("*.py") if "migrations" not in p.parts]


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


@pytest.mark.parametrize("package", PACKAGES)
def test_no_sending_and_network_reads_only_in_two_modules(package):
    assert modules(package)
    for path in modules(package):
        for name in imports(path):
            root = name.split(".")[0]
            assert root not in SENDING, path
            assert not name.startswith(("django.core.mail", "urllib.request")), path
            if root in NETWORK and (package, path.name) != LOCAL_MODEL:
                assert str(path.relative_to(settings.BASE_DIR)) in MAY_READ_THE_WEB, path


def test_the_model_request_cannot_leave_this_computer(settings, monkeypatch):
    path = settings.BASE_DIR / "core" / "llm" / "local_model.py"
    network = [name for name in imports(path) if name.split(".")[0] in NETWORK]
    assert network == ["urllib3"]
    sent = []
    monkeypatch.setattr(local_model.urllib3, "request", lambda *a, **k: sent.append((a, k)))
    for address in (
        "https://models.example.com",
        "http://192.168.1.5:11567",
        "http://127.0.0.1.example.com",
        "http://127.0.0.1@example.com",
        "//example.com",
        "",
    ):
        settings.VOICE = {**settings.VOICE, "model_url": address}
        with pytest.raises(local_model.ModelProblem, match="this computer"):
            local_model._post({})
    assert sent == []
    settings.VOICE = {**settings.VOICE, "model_url": "http://127.0.0.1:11567"}
    local_model._post({})
    [(_, options)] = sent
    assert options["redirect"] is False  # A redirect could lead elsewhere.
    source = ast.parse(path.read_text(encoding="utf-8"))
    used = [
        n.attr
        for n in ast.walk(source)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == "urllib3"
    ]
    assert sorted(used) == ["BaseHTTPResponse", "Timeout", "exceptions", "request"]


def test_website_reader_only_performs_get_requests():
    source = (settings.BASE_DIR / "integrations/scraping/web.py").read_text(encoding="utf-8")
    calls = [
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("urlopen", "request", "post", "put")
    ]
    assert calls == ["GET"]


@pytest.mark.parametrize("package", PACKAGES)
def test_no_campaign_value_is_hardcoded(package, config):
    banned = [config["city"], "Nuremberg", config["region"], config["persona"], "CFO", "1040"]
    for path in modules(package):
        text = path.read_text(encoding="utf-8")
        assert not [word for word in banned if word in text], path
