"""Speech tools as a separate local process, run with the Python of the speech environment.

It reads one JSON request per line and writes one JSON answer per line. It opens no network
connection and no microphone; it only sees the files it is given. German is spoken by Piper,
English by the voice built into macOS. Django never imports this file.

    python speech_worker.py LISTEN_MODEL SPEAK_MODEL
"""

import json
import os
import subprocess
import sys
import wave

import numpy as np
from piper_tts import PiperVoice
from pywhispercpp.model import Model

LISTEN_RATE = 16_000
SPEAK_RATE = 22_050
QUIET = 0.01  # Louder than this counts as speech. Whisper invents words for silence.
PAUSE_S = 0.4


def read(path: str) -> tuple[np.ndarray, int]:
    with wave.open(path, "rb") as file:
        data = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)
        return data.astype(np.float32) / 32768, file.getframerate()


def write(path: str, sound: np.ndarray, rate: int) -> None:
    with wave.open(path, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((np.clip(sound, -1, 1) * 32767).astype(np.int16).tobytes())


def resample(sound: np.ndarray, old: int, new: int) -> np.ndarray:
    if old == new or not len(sound):
        return sound
    places = np.arange(int(len(sound) * new / old)) * old / new
    return np.interp(places, np.arange(len(sound)), sound).astype(np.float32)


def has_speech(sound: np.ndarray, rate: int) -> bool:
    """At least a fifth of a second in total is clearly louder than silence."""
    size = rate // 50
    frames = sound[: len(sound) // size * size].reshape(-1, size)
    return int((np.sqrt((frames**2).mean(axis=1)) > QUIET).sum()) >= 10 if len(frames) else False


def main() -> None:
    # The speech libraries print to standard output, which must only carry answers.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    listen = Model(sys.argv[1], language="de", n_threads=4, print_progress=False)
    # Without the German voice, an English call can still be held.
    speak = PiperVoice.load(sys.argv[2]) if os.path.exists(sys.argv[2]) else None

    def hear(request: dict) -> dict:
        sound, rate = read(request["path"])
        if not has_speech(sound, rate):
            return {"text": ""}
        # Whisper needs a little more than one second.
        sound = np.pad(resample(sound, rate, LISTEN_RATE), (0, LISTEN_RATE // 2))
        return {
            "text": " ".join(
                s.text.strip()
                for s in listen.transcribe(sound, language=request.get("language", "de"))
            ).strip()
        }

    def say(request: dict) -> dict:
        if voice := request.get("mac_voice"):
            form = f"--data-format=LEI16@{SPEAK_RATE}"
            command = ["/usr/bin/say", "-v", voice, "-o", request["path"], form, "-f", "-"]
            text = request["text"].encode()  # Never part of the command.
            subprocess.run(command, input=text, check=True, timeout=25)  # noqa: S603 - fixed program
            return {}
        if speak is None:
            raise FileNotFoundError(sys.argv[2])
        chunks = list(speak.synthesize(request["text"]))
        sound = np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in chunks])
        write(request["path"], sound.astype(np.float32) / 32768, chunks[0].sample_rate)
        return {}

    def join(request: dict) -> dict:
        """Both voices one after the other, at the higher rate so neither loses quality."""
        parts = [read(path) for path in request["paths"]]
        rate = max(rate for _, rate in parts)
        pause = np.zeros(int(rate * PAUSE_S), dtype=np.float32)
        write(
            request["path"],
            np.concatenate([x for s, r in parts for x in (resample(s, r, rate), pause)]),
            rate,
        )
        return {}

    print(json.dumps({"ready": True}), file=answers, flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        try:
            answer = {"hear": hear, "say": say, "join": join}[request["do"]](request)
        except Exception as error:  # One bad file must not end the call.
            answer = {"error": type(error).__name__}
        print(json.dumps(answer), file=answers, flush=True)


if __name__ == "__main__":
    main()
