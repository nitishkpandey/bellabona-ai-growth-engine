"""./dev builds the dashboard if it can, and says what is missing if there is none at all."""

import importlib.util
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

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


def cannot_build(dev, tool):
    if tool != "none":
        pnpm(dev, "exit 127" if tool == "without Node" else "exit 1")
    if tool == "failing build":
        (dev.ROOT / "bin" / "node").symlink_to("/bin/sh")


def test_a_restart_without_any_build_ends_instead_of_waiting(running, start, monkeypatch):
    """Building by hand changes no file that would wake it up again."""
    (start.DASHBOARD / "dist" / "index.html").unlink()
    monkeypatch.setenv(start.RESTARTED, "1")
    with pytest.raises(SystemExit) as stopped:
        start.main()
    assert "never built" in str(stopped.value)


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
def test_an_earlier_build_is_used_if_nothing_can_be_built(start, capfd, tool):
    page = built(start, -10)
    cannot_build(start, tool)
    start.build_dashboard()  # Must not end the program.
    assert "older than its source" in capfd.readouterr().out
    assert page.read_text() == "built before"


@pytest.mark.parametrize("tool", ["none", "without Node", "failing build"])
def test_a_fresh_checkout_that_cannot_be_built_says_what_to_do(start, tool):
    """Not the older overview, which looks like another application."""
    cannot_build(start, tool)
    with pytest.raises(SystemExit) as stopped:
        start.build_dashboard()
    said = str(stopped.value)
    assert "pnpm install --frozen-lockfile" in said and str(start.ROOT) in said
    assert ("Install Node.js 22.12" in said) == (tool != "failing build")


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
    assert len(list(folder.iterdir())) == 4  # Until the start has succeeded, all stay.
    start.finished(start.database_file())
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
    built(start, 10)
    happened = []

    class Server:
        pid = 0
        ended = None

        def poll(self):
            return self.ended

    servers = [Server(), Server()]
    (start.ROOT / "backend").mkdir()
    monkeypatch.setattr("sys.argv", ["dev"])
    monkeypatch.setenv("BACKEND_DB", str(start.ROOT / "crm.sqlite3"))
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


BREAKS_THE_DATABASE = """
import os, sqlite3, sys
if "--check" in sys.argv:
    sys.exit(not os.path.exists("repaired"))
with sqlite3.connect(os.environ["BACKEND_DB"]) as crm:
    if sys.argv[1] == "migrate" and not os.path.exists("repaired"):
        crm.execute("UPDATE lead SET name = name || ' damaged'")
        crm.commit()
        sys.exit(1)
print(True)
"""


@pytest.fixture
def failing(start, monkeypatch):
    """prepare() with a real database, whose migration damages it and then fails."""
    database = start.ROOT / "crm.sqlite3"
    with sqlite3.connect(database) as crm:
        crm.execute("CREATE TABLE lead (name TEXT)")
        crm.execute("INSERT INTO lead VALUES ('known record')")
    crm.close()
    (start.ROOT / "manage.py").write_text(BREAKS_THE_DATABASE)
    monkeypatch.setenv("BACKEND_DB", str(database))
    monkeypatch.setattr(start, "BACKEND", start.ROOT)
    monkeypatch.setattr(start, "PYTHON", sys.executable)
    seconds = iter(range(100_000, 200_000))  # Each attempt has a time of its own.
    monkeypatch.setattr(start.time, "strftime", lambda _: f"2026-12-29-{next(seconds)}")
    return start


def restored(start) -> list[str]:
    """What each copy holds once it is put back as a database of its own."""
    found = []
    for copy in sorted((start.ROOT / "backups").glob("*.sqlite3")):
        back = start.ROOT / "restored.sqlite3"
        back.write_bytes(copy.read_bytes())
        with sqlite3.connect(back) as crm:
            assert crm.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            found += [name for (name,) in crm.execute("SELECT name FROM lead")]
        crm.close()
    return found


def test_failed_starts_in_a_row_keep_the_copy_from_before_the_first(failing):
    for _ in range(4):
        with pytest.raises(subprocess.CalledProcessError):
            failing.prepare()
    assert restored(failing) == ["known record"]


def test_after_a_repair_the_next_change_is_copied_again(failing):
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    (failing.ROOT / "repaired").touch()
    failing.prepare()
    with sqlite3.connect(failing.ROOT / "crm.sqlite3") as crm:
        crm.execute("UPDATE lead SET name = 'newer record'")
    crm.close()
    (failing.ROOT / "repaired").unlink()
    for _ in range(3):
        with pytest.raises(subprocess.CalledProcessError):
            failing.prepare()
    assert restored(failing) == ["known record", "newer record"]


def test_work_done_after_a_failed_start_is_copied_too(failing):
    """Somebody repaired the tables by hand and went on working without ./dev."""
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    with sqlite3.connect(failing.ROOT / "crm.sqlite3") as crm:
        crm.execute("UPDATE lead SET name = 'work since then'")
    crm.close()
    for _ in range(3):
        with pytest.raises(subprocess.CalledProcessError):
            failing.prepare()
    assert restored(failing) == ["known record", "work since then"]


def test_a_copy_that_could_not_be_finished_replaces_no_good_one(failing, monkeypatch):
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    (failing.ROOT / "repaired").touch()
    failing.prepare()
    (failing.ROOT / "repaired").unlink()

    def full_disk(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(failing.os, "replace", full_disk)
    for _ in range(3):
        with pytest.raises(OSError, match="No space"):
            failing.prepare()
    assert restored(failing) == ["known record"]


def killed(start) -> None:
    """The power goes off in the middle of a migration: nothing after it runs."""
    start.keep_a_copy()
    subprocess.run([start.PYTHON, "manage.py", "migrate"], cwd=start.BACKEND)  # noqa: S603


@pytest.mark.parametrize("order", ["kkkkkk", "fkfkfk", "kfkfkf", "ffkkff"])
def test_the_copy_from_before_the_first_failure_outlives_any_mix(failing, order):
    for how in order:
        if how == "k":
            killed(failing)
        else:
            with pytest.raises(subprocess.CalledProcessError):
                failing.prepare()
    assert restored(failing)[0] == "known record"


@pytest.mark.parametrize("then", ["kkk", "kfkk", "fkkkkk"])
def test_work_between_two_failures_outlives_any_mix(failing, then):
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    with sqlite3.connect(failing.database_file()) as crm:
        crm.execute("UPDATE lead SET name = 'work since then'")
    crm.close()
    for how in then:
        if how == "k":
            killed(failing)
        else:
            with pytest.raises(subprocess.CalledProcessError):
                failing.prepare()
    assert restored(failing)[:2] == ["known record", "work since then"]


@pytest.mark.parametrize("note", ["empty", "gone"])
def test_a_lost_note_costs_no_copy(failing, note):
    for number in range(4):
        with sqlite3.connect(failing.database_file()) as crm:
            crm.execute("UPDATE lead SET name = ?", (f"work {number}",))
        crm.close()
        killed(failing)
        kept = failing.unfinished_change(failing.database_file())
        kept.write_text("") if note == "empty" else kept.unlink()
    assert restored(failing) == [f"work {number}" for number in range(4)]


def test_a_copy_put_back_by_moving_it_costs_no_other(failing):
    killed(failing)
    with sqlite3.connect(failing.database_file()) as crm:
        crm.execute("UPDATE lead SET name = 'work since then'")
    crm.close()
    killed(failing)
    for _ in range(3):
        first = min((failing.ROOT / "backups").glob("*.sqlite3"))
        if "known record" in restored(failing):
            first.rename(failing.database_file())
        killed(failing)
    assert "work since then" in restored(failing)


def test_a_start_that_fails_after_the_tables_changed_costs_no_copy(running, tmp_path):
    dev, servers, _, patch = running
    database = tmp_path / "crm.sqlite3"
    patch.setenv("BACKEND_DB", str(database))
    (tmp_path / "backups").mkdir()
    names = [f"crm-2026-12-29-18000{number}.sqlite3" for number in range(4)]
    for name in names:
        (tmp_path / "backups" / name).touch()
    dev.note(dev.unfinished_change(database), names[0])

    def stopped(*_):
        raise SystemExit("A server did not start.")

    patch.setattr(dev, "wait_for", stopped)
    with pytest.raises(SystemExit):
        dev.main()
    assert sorted(path.name for path in (tmp_path / "backups").iterdir()) == names
    patch.setattr(dev, "serve", lambda *_: servers[1])
    patch.setattr(dev, "wait_for", lambda *_: setattr(servers[1], "ended", 1))
    with pytest.raises(SystemExit):
        dev.main()
    left = sorted(path.name for path in (tmp_path / "backups").iterdir())
    assert left == [names[0], *names[2:]]


def test_a_clock_set_back_does_not_make_the_newest_copy_the_oldest(failing):
    for _ in range(3):
        killed(failing)
    for copy in (failing.ROOT / "backups").iterdir():
        os.utime(copy, (4_000_000_000, 4_000_000_000))  # Made before the clock was set back.
    with sqlite3.connect(failing.database_file()) as crm:
        crm.execute("UPDATE lead SET name = 'work since then'")
    crm.close()
    killed(failing)
    failing.finished(failing.database_file())
    assert restored(failing)[-1] == "work since then"


def test_an_empty_note_removes_nothing_even_after_a_success(failing):
    for _ in range(4):
        killed(failing)
    failing.unfinished_change(failing.database_file()).write_text("")
    failing.finished(failing.database_file())
    assert len(restored(failing)) == 4


def test_two_copies_in_one_second_do_not_replace_each_other(failing, monkeypatch):
    monkeypatch.setattr(failing.time, "strftime", lambda _: "2026-10-25-023000")
    killed(failing)
    killed(failing)
    assert restored(failing) == ["known record", "known record damaged"]


def test_old_copies_are_removed_again_once_starts_succeed(failing):
    for _ in range(5):
        killed(failing)
    (failing.ROOT / "repaired").touch()
    failing.prepare()
    failing.finished(failing.database_file())
    copies = restored(failing)
    assert copies[0] == "known record" and len(copies) == failing.COPIES + 1


def test_an_unfinished_change_that_succeeds_protects_no_copy_any_more(failing):
    for _ in range(3):
        killed(failing)
    (failing.ROOT / "repaired").touch()
    failing.prepare()
    failing.finished(failing.database_file())
    assert not failing.unfinished_change(failing.database_file()).exists()


def test_a_database_that_cannot_be_read_does_not_hide_why_the_start_failed(failing):
    with sqlite3.connect(failing.database_file()) as crm:
        crm.execute("CREATE TABLE other (text TEXT)")
        crm.execute("INSERT INTO other VALUES (CAST(X'ff' AS TEXT))")  # No text at all.
    crm.close()
    for _ in range(3):
        with pytest.raises(subprocess.CalledProcessError):
            failing.prepare()
    assert restored(failing)[0] == "known record"


def test_a_damaged_file_is_named_and_the_copies_stay(failing):
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    failing.database_file().write_bytes(b"no database at all" * 100)
    with pytest.raises(SystemExit, match="cannot be read"):
        failing.prepare()
    assert restored(failing) == ["known record"]


def test_a_clock_set_back_does_not_remove_the_copy_just_made(failing, monkeypatch):
    folder = failing.ROOT / "backups"
    folder.mkdir()
    for later in ("2027-01-01-000001", "2027-01-01-000002"):
        (folder / f"crm-{later}.sqlite3").write_bytes(b"")
    with pytest.raises(subprocess.CalledProcessError):
        failing.prepare()
    assert "crm-2026-12-29-100000.sqlite3" in {path.name for path in folder.iterdir()}


def start_stop(dev):
    """The real stop(), which the fixture replaces."""
    loader = SourceFileLoader("dev_again", str(DEV))
    spec = importlib.util.spec_from_loader("dev_again", loader)
    assert spec
    fresh = importlib.util.module_from_spec(spec)
    loader.exec_module(fresh)
    return fresh.stop


def ctrl_c_after(dev, patch, looks):
    """Ctrl+C while main() waits. Only its own clock is replaced, not that of the whole process."""
    left = iter(range(looks))

    def nap(_):
        if next(left, None) is None:
            raise KeyboardInterrupt

    patch.setattr(dev, "time", SimpleNamespace(sleep=nap, monotonic=time.monotonic))


def model_of(dev, script):
    folder = dev.ROOT / "local"
    folder.mkdir()
    (folder / "local.sh").write_text(script)


def test_the_voice_model_starts_with_the_app_and_stops_with_it(running, capfd):
    dev, _, happened, patch = running
    model_of(dev, "exec /bin/sleep 60")
    patch.setattr(dev, "is_free", lambda port: True)
    warmed = []
    patch.setattr(dev, "warm_up", lambda model: warmed.append(True))
    patch.setattr(dev, "wait_for", lambda *_: None)
    ctrl_c_after(dev, patch, 0)
    stopped, real = [], start_stop(dev)
    patch.setattr(dev, "stop", lambda found: (stopped.extend(found[2:]), real(found[2:])))
    dev.main()
    assert warmed == [True] and [model.poll() is None for model in stopped] == [False]


@pytest.mark.parametrize("there, free", [(False, True), (True, False)])
def test_without_the_speech_tools_or_beside_a_running_model_nothing_starts(start, there, free):
    if there:
        model_of(start, "exit 1")
    start.is_free = lambda port: free
    assert start.serve_model() is None


def test_a_model_that_stops_ends_only_the_voice_agent(running, capfd):
    dev, servers, happened, patch = running
    model_of(dev, "exit 1")
    patch.setattr(dev, "is_free", lambda port: True)
    patch.setattr(dev, "warm_up", lambda model: None)
    patch.setattr(dev, "wait_for", lambda *_: None)
    ctrl_c_after(dev, patch, 3)
    dev.main()  # Four naps long the app kept running without the model.
    assert happened == ["stopped 3"]


def test_with_no_restart_a_change_is_left_alone(running, capfd):
    dev, _, happened, patch = running
    patch.setattr("sys.argv", ["dev", "--no-restart"])
    patch.setattr(dev, "wait_for", lambda *_: (dev.ROOT / "backend" / "new.py").write_text("x"))
    ctrl_c_after(dev, patch, 3)
    dev.main()
    assert happened == ["stopped 2"]


def test_a_model_that_ends_at_once_is_not_waited_for(start, monkeypatch, capfd):
    model_of(start, "exit 1")
    monkeypatch.setattr(start, "is_free", lambda port: True)
    model = start.serve_model()
    model.wait(timeout=10)
    began = time.monotonic()
    assert start.warm_up(model) is None and time.monotonic() - began < 2
    assert "voice agent" in capfd.readouterr().out


def test_with_no_restart_a_server_that_stops_still_ends_the_program(running):
    dev, servers, _, patch = running
    patch.setattr("sys.argv", ["dev", "--no-restart"])
    patch.setattr(dev, "wait_for", lambda *_: setattr(servers[1], "ended", 1))
    with pytest.raises(SystemExit):
        dev.main()


@pytest.mark.parametrize("above, found", [("/x/dev", 7), ("/x/dev --no-restart", 7), ("zsh", 5)])
def test_an_older_copy_is_found_with_and_without_the_option(start, monkeypatch, above, found):
    said = {
        "lsof -nP": ["5"],
        "ps -o command= -p 5": [f"python manage.py runserver {start.HOST}:{start.CRM}"],
        "lsof -a": [f"n{start.BACKEND}"],
        "ps -o ppid= -p 5": ["7"],
        "ps -o command= -p 7": [above],
    }
    monkeypatch.setattr(
        start,
        "_lines",
        lambda command: next(v for k, v in said.items() if " ".join(command).startswith(k)),
    )
    assert start.older_copy() == found
