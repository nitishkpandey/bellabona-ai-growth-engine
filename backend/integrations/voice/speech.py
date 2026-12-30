"""Listening and speaking through the local speech worker, and the private sound files."""

import io
import json
import re
import selectors
import subprocess
import threading
import wave
from pathlib import Path

from django.conf import settings

WORKER = Path(__file__).parent / "speech_worker.py"
TOOLS = ("python", "listen_model")  # For every language.
VOICES = {"de": "speak_model", "en": "mac_say"}
AND = {"de": " und ", "en": " and "}
_NOISE = re.compile(r"\[[^\]]*\]|\([^)]*\)")  # Whisper notes "[BLANK_AUDIO]" or "(water running)".
MAX_SECONDS = 27  # Stays below the size Django accepts for one request.
MAX_BYTES = 48_000 * 2 * MAX_SECONDS + 1000


class SpeechProblem(Exception):
    """The speech tools are missing, too slow or could not read a file."""


def missing_tools(language: str | None = None) -> list[str]:
    """The local speech tools that are not on this computer, for listening or a whole call."""
    names = (*TOOLS, VOICES[language]) if language else TOOLS
    tools = [Path(settings.VOICE[name]) for name in names]
    return [tool.name for tool in tools if not tool.exists()]


class SpeechWorker:
    """One process for all calls, because loading the models takes seconds."""

    def __init__(self):
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None

    def _start(self) -> subprocess.Popen:
        tools = [settings.VOICE[name] for name in (*TOOLS, "speak_model")]
        if missing := missing_tools():
            raise SpeechProblem(f"Missing speech tools: {', '.join(missing)}.")
        python, *models = map(str, tools)
        process = subprocess.Popen(  # noqa: S603 - fixed program from the settings, no shell
            [python, str(WORKER), *models],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self._process = process
        self._read(process)
        return process

    def _read(self, process: subprocess.Popen) -> dict:
        assert process.stdout  # noqa: S101 - always a pipe, see _start
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            ready = selector.select(settings.VOICE["speech_timeout_s"])
        line = process.stdout.readline() if ready else b""
        if not line:
            self.close()
            raise SpeechProblem("The speech tools did not answer.")
        return json.loads(line)

    def ask(self, **request) -> dict:
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None:
                process = self._start()
            try:
                assert process.stdin  # noqa: S101 - always a pipe, see _start
                process.stdin.write(json.dumps(request).encode() + b"\n")
                process.stdin.flush()
            except OSError as error:
                self.close()
                raise SpeechProblem("The speech tools stopped.") from error
            answer = self._read(process)
        if "error" in answer:
            raise SpeechProblem(f"The speech tools reported {answer['error']}.")
        return answer

    def close(self) -> None:
        if self._process:
            self._process.kill()
            self._process.wait()
            self._process = None


worker = SpeechWorker()


def check_recording(data: bytes) -> None:
    """Only a short, plain recording from the call page is accepted."""
    if len(data) > MAX_BYTES:
        raise SpeechProblem("The recording is too long.")
    try:
        with wave.open(io.BytesIO(data)) as file:
            plain = file.getnchannels() == 1 and file.getsampwidth() == 2
            rate, frames = file.getframerate(), file.getnframes()
    except (wave.Error, EOFError) as error:
        raise SpeechProblem("This is not a WAV recording.") from error
    if not plain or not 8_000 <= rate <= 48_000 or frames > rate * MAX_SECONDS:
        raise SpeechProblem("The recording has the wrong format.")


def hear(path: Path, language: str = "de") -> str:
    text = worker.ask(do="hear", path=str(path), language=language)["text"]
    return " ".join(_NOISE.sub(" ", text).split())


def say(text: str, path: Path, language: str = "de") -> None:
    voice = {"mac_voice": settings.VOICE["mac_voice"]} if VOICES[language] == "mac_say" else {}
    worker.ask(do="say", text=text.replace("&", AND[language]), path=str(path), **voice)
    path.chmod(0o600)


def join(paths: list[Path], target: Path) -> None:
    worker.ask(do="join", paths=[str(path) for path in paths], path=str(target))
    target.chmod(0o600)
