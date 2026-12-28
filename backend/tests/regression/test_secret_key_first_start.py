"""The private key file of the local site, made on the first start."""

import os
import secrets
import stat
import subprocess
import sys

import pytest

from config import settings as local

STARTER = """
import sys
from pathlib import Path
from config import settings
settings.VAR_DIR = Path(sys.argv[1])
print("ready", flush=True)
sys.stdin.readline()
print(settings._secret_key())
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.delenv("BACKEND_SECRET_KEY", raising=False)
    monkeypatch.setattr(local, "VAR_DIR", tmp_path)
    return tmp_path


def test_a_second_start_never_sees_an_unfinished_key(folder, monkeypatch):
    make, second = secrets.token_urlsafe, []

    def start_again_meanwhile(size):
        monkeypatch.setattr(secrets, "token_urlsafe", make)
        second.append(local._secret_key())
        return make(size)

    monkeypatch.setattr(secrets, "token_urlsafe", start_again_meanwhile)
    first = local._secret_key()
    assert len(first) >= 50
    assert second == [first]


def test_processes_that_start_together_get_the_same_key(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "BACKEND_SECRET_KEY"}
    for number in range(3):
        folder = tmp_path / str(number)
        folder.mkdir()
        starters = [
            subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", STARTER, str(folder)],
                cwd=local.BASE_DIR,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            for _ in range(6)
        ]
        for starter in starters:
            assert starter.stdout and starter.stdout.readline() == "ready\n"
        keys = {starter.communicate("\n", timeout=30)[0].strip() for starter in starters}
        assert [starter.returncode for starter in starters] == [0] * 6
        assert len(keys) == 1
        assert len(keys.pop()) >= 50
        assert [p.name for p in folder.iterdir()] == ["secret_key"]  # No leftovers.


def test_the_new_file_is_private_and_an_existing_key_stays(folder):
    key, path = local._secret_key(), folder / "secret_key"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text() == key
    path.write_text("an-older-key\n")
    assert local._secret_key() == "an-older-key"
    assert path.read_text() == "an-older-key\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_key_from_the_environment_wins_and_writes_nothing(folder, monkeypatch):
    monkeypatch.setenv("BACKEND_SECRET_KEY", "chosen-by-the-operator")
    assert local._secret_key() == "chosen-by-the-operator"
    assert list(folder.iterdir()) == []
