"""Tests for the ffmpeg helpers with real ffmpeg subprocesses."""

import subprocess
from pathlib import Path

import pytest

from app.services.ffmpeg import ensure_mp3
from app.services.ffmpeg import get_audio_codec
from app.services.ffmpeg import get_duration


def make_audio(path: Path, codec: str, duration_seconds: int = 3) -> None:
    subprocess.run(
        [
            "ffmpeg", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-t", str(duration_seconds),
            "-c:a", codec,
            "-f", "wav" if codec.startswith("pcm") else "mp3",
            str(path), "-y",
        ],
        check=True,
    )


async def test_ensure_mp3_transcodes_wav_in_place(tmp_path):
    song = tmp_path / "upload.mp3"
    make_audio(song, "pcm_s16le")

    await ensure_mp3(song, max_duration_seconds=600)

    assert await get_audio_codec(song) == "mp3"
    assert abs(await get_duration(song) - 3) < 0.2
    assert list(tmp_path.iterdir()) == [song]


async def test_ensure_mp3_leaves_mp3_untouched(tmp_path):
    song = tmp_path / "upload.mp3"
    make_audio(song, "libmp3lame")
    original = song.read_bytes()

    await ensure_mp3(song, max_duration_seconds=1)

    assert song.read_bytes() == original


async def test_ensure_mp3_rejects_audio_over_the_limit(tmp_path):
    song = tmp_path / "upload.mp3"
    make_audio(song, "pcm_s16le", duration_seconds=3)

    with pytest.raises(ValueError, match="needs transcoding"):
        await ensure_mp3(song, max_duration_seconds=2)

    assert await get_audio_codec(song) == "pcm_s16le"


async def test_ensure_mp3_rejects_files_without_audio(tmp_path):
    song = tmp_path / "upload.mp3"
    song.write_bytes(b"not audio")

    with pytest.raises((ValueError, RuntimeError)):
        await ensure_mp3(song, max_duration_seconds=600)
