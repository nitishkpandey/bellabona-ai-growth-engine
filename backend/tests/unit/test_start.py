"""./dev builds the dashboard if it can, and starts the app in any case."""

import importlib.util
import os
import signal
import socket
import sqlite3
import subprocess
import sys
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


def test_it_also_starts_with_the_older_python_of_macos():
    """`python3` may be 3.9 there, which is older than the Python of the app itself."""
    old = Path("/usr/bin/python3")
    python = str(old) if old.exists() else sys.executable
    code = f"import runpy; runpy.run_path({str(DEV)!r}, run_name='only_read')"
    done = subprocess.run([python, "-B", "-c", code], capture_output=True, text=True, timeout=60)  # noqa: S603
    assert done.returncode == 0, done.stderr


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


def test_every_change_of_the_program_is_noticed_but_not_its_data(start):
    code = start.ROOT / "backend" / "crm"
    private = start.ROOT / "backend" / "var"
    code.mkdir(parents=True)
    private.mkdir()
    (code / "admin.py").write_text("old")
    seen = start.fingerprint()
    (private / "notes.json").write_text("{}")
    (code / "notes.txt").write_text("not read by the program")
    assert start.fingerprint() == seen
    (code / "language.py").write_text("a new file")  # As in the error of 29 December.
    added = start.fingerprint()
    assert added != seen
    (code / "admin.py").unlink()
    assert start.fingerprint() != added


def test_an_existing_database_is_copied_before_its_tables_change(start, monkeypatch, capfd):
    database = start.ROOT / "crm.sqlite3"
    with sqlite3.connect(database) as crm:
        crm.execute("PRAGMA journal_mode=WAL")
        crm.execute("CREATE TABLE lead (name TEXT)")
        crm.execute("INSERT INTO lead VALUES ('kept')")
        crm.commit()
        monkeypatch.setenv("BACKEND_DB", str(database))
        monkeypatch.setattr(start, "BACKEND", start.ROOT)
        for up_to_date in (True, False):
            monkeypatch.setattr(start, "PYTHON", "true" if up_to_date else "false")
            monkeypatch.setenv("PATH", "/usr/bin:/bin")
            start.keep_a_copy()
            copies = list((start.ROOT / "backups").glob("*")) if not up_to_date else []
            assert len(copies) == (not up_to_date)
    assert copies[0].stat().st_mode & 0o077 == 0
    with sqlite3.connect(copies[0]) as copy:
        assert copy.execute("SELECT name FROM lead").fetchall() == [("kept",)]
    assert str(copies[0]) in capfd.readouterr().out


def test_another_program_on_the_port_is_named_and_never_stopped(start, monkeypatch):
    with socket.socket() as other:
        other.bind((start.HOST, 0))
        other.listen()
        monkeypatch.setattr(start, "CRM", other.getsockname()[1])
        monkeypatch.setattr(start.os, "kill", lambda *_: pytest.fail("stopped a foreign program"))
        with pytest.raises(SystemExit, match="another program"):
            start.free_the_ports()


def test_only_the_newest_copies_of_the_database_are_kept(start, monkeypatch):
    """An erased person must not stay on file in old copies for ever."""
    sqlite3.connect(start.ROOT / "crm.sqlite3").executescript("CREATE TABLE lead (name TEXT);")
    folder = start.ROOT / "backups"
    folder.mkdir()
    for name in ("crm-2026-01-01-000000", "crm-2026-01-02-000000", "crm-before-name-2026-12-29"):
        (folder / f"{name}.sqlite3").touch()
    monkeypatch.setenv("BACKEND_DB", str(start.ROOT / "crm.sqlite3"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(start, "BACKEND", start.ROOT)
    monkeypatch.setattr(start, "PYTHON", "false")
    start.keep_a_copy()
    left = sorted(path.stem for path in folder.iterdir())
    assert len(left) == 3 and left[0] == "crm-2026-01-02-000000"
    assert left[2] == "crm-before-name-2026-12-29"  # Somebody else's file.


def test_building_the_dashboard_is_not_a_change_of_the_program(start):
    made = start.ROOT / "frontend" / "apps" / "dashboard" / "dist" / "assets"
    made.mkdir(parents=True)
    seen = start.fingerprint()
    (made / "index.js").write_text("built")
    assert start.fingerprint() == seen


@pytest.fixture
def running(start, monkeypatch):
    """main() with servers that do nothing. Returns what happened, in order."""
    happened = []

    class Server:
        pid = 0
        ended = None

        def poll(self):
            return self.ended

    servers = [Server(), Server()]
    (start.ROOT / "backend").mkdir()
    monkeypatch.setattr("sys.argv", ["dev"])
    monkeypatch.setattr(start, "PYTHON", DEV)
    monkeypatch.setattr(start, "QUIET", 0)
    monkeypatch.setattr(start, "free_the_ports", lambda: None)
    monkeypatch.setattr(start, "prepare", lambda: None)
    waiting = iter(servers)
    monkeypatch.setattr(start, "serve", lambda *_: next(waiting))
    monkeypatch.setattr(start, "stop", lambda found: happened.append(f"stopped {len(found)}"))

    def execv(*_):
        happened.append(f"started again {os.environ.get(start.RESTARTED)}")
        raise KeyError("a new process")

    monkeypatch.setattr(start.os, "execv", execv)
    before = {
        sign: signal.getsignal(sign) for sign in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    yield start, servers, happened, monkeypatch
    for sign, handler in before.items():
        signal.signal(sign, handler)
    os.environ.pop(start.RESTARTED, None)


def test_a_change_stops_both_servers_and_starts_once(running):
    dev, _, happened, patch = running
    file = dev.ROOT / "backend" / "new.py"
    patch.setattr(dev, "wait_for", lambda *_: file.write_text("while it runs"))
    with pytest.raises(KeyError):
        dev.main()
    assert happened == ["stopped 2", "started again 1"]


@pytest.mark.parametrize("again", [False, True])
def test_code_that_does_not_start_ends_only_a_first_start(running, again, capfd):
    dev, _, happened, patch = running
    file = dev.ROOT / "backend" / "broken.py"

    def prepare():
        file.write_text("repaired, seen by the next look")
        raise subprocess.CalledProcessError(3, "migrate")

    patch.setattr(dev, "prepare", prepare)
    if again:
        patch.setenv(dev.RESTARTED, "1")
    with pytest.raises(KeyError if again else SystemExit):
        dev.main()
    assert happened == (["stopped 0", "started again 1"] if again else ["stopped 0"])
    assert ("Waiting for the next change" in capfd.readouterr().out) == again


def test_a_server_that_stops_later_ends_the_program_also_after_a_restart(running):
    dev, servers, happened, patch = running
    patch.setenv(dev.RESTARTED, "1")
    patch.setattr(dev, "wait_for", lambda *_: setattr(servers[1], "ended", 1))
    with pytest.raises(SystemExit):
        dev.main()
    assert happened == ["stopped 2"]
