"""A film: every frame is drawn here and written as H.264."""

from pathlib import Path

import imageio_ffmpeg

from engines.creative_engine.templates.shared import Film


def save(film: Film, folder: Path, size: tuple[int, int], fps: int) -> list[Path]:
    path = folder / "video.mp4"
    writer = imageio_ffmpeg.write_frames(
        str(path),
        size,
        fps=fps,
        codec="libx264",
        pix_fmt_in="rgb24",
        pix_fmt_out="yuv420p",
        macro_block_size=2,
        output_params=["-crf", "18", "-movflags", "+faststart", "-loglevel", "error"],
    )
    writer.send(None)
    try:
        for number in range(round(film.seconds * fps)):
            writer.send(film.frame(number / fps).tobytes())
    finally:
        writer.close()
    return [path]
