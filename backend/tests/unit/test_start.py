"""./dev builds the dashboard if it can, and starts the app in any case."""

import importlib.util
import os
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[3] / "dev"


@pytest.fixture
def start(tmp_path, monkeypatch):
    """./dev in a small copy of the repository, with an empty PATH."""
    loader = SourceFileLoader("dev", str(DEV))
    spec = importlib.util.spec_from_loader("dev", loader)
    assert spec
    dev = importlib.util.module_from_spec(spec)
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    loader.exec_module(dev)
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "DASHBOARD", tmp_path / "dashboard")
    (dev.DASHBOARD / "src").mkdir(parents=True)
    for name in ("dashboard/index.html", "dashboard/package.json", "dashboard/vite.config.ts"):
        (tmp_path / name).touch()
    (tmp_path / "pnpm-lock.yaml").touch()
    (dev.DASHBOARD / "src" / "main.tsx").touch()
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    return dev


def pnpm(dev, script):
    (dev.ROOT / "node_modules").mkdir()
    program = dev.ROOT / "bin" / "pnpm"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o700)


def built(dev, age):
    page = dev.DASHBOARD / "dist" / "index.html"
    page.parent.mkdir()
    page.write_text("built before")
    when = (dev.DASHBOARD / "src" / "main.tsx").stat().st_mtime + age
    os.utime(page, (when, when))
    return page


def test_a_current_dashboard_is_not_built_again(start, capfd):
    built(start, 10)
    pnpm(start, "echo built again")
    start.build_dashboard()
    assert capfd.readouterr().out == ""


def test_a_changed_dashboard_is_built_without_the_password(start, monkeypatch, capfd):
    built(start, -10)
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", "only-for-this-test")
    monkeypatch.setenv("BACKEND_SECRET_KEY", "only-for-this-test")
    pnpm(start, 'echo "ran $1, password [$DJANGO_SUPERUSER_PASSWORD$BACKEND_SECRET_KEY]"')
    start.build_dashboard()
    assert "ran build, password []" in capfd.readouterr().out


@pytest.mark.parametrize("tool", ["none", "without Node", "failing build"])
@pytest.mark.parametrize("before", [True, False])
def test_the_app_starts_although_nothing_can_be_built(start, capfd, tool, before):
    page = built(start, -10) if before else None
    if tool != "none":
        pnpm(start, "exit 127" if tool == "without Node" else "exit 1")
    start.build_dashboard()  # Must not end the program.
    said = capfd.readouterr().out
    assert ("older than its source" if before else "simple overview") in said
    assert page is None or page.read_text() == "built before"
