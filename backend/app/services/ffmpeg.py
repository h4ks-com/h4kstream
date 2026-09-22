"""FFmpeg utility functions for audio processing."""

import asyncio
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

TRANSCODE_TIMEOUT_SECONDS = 120.0


async def trim_silence(
    input_path: Path,
    output_codec: str = "libmp3lame",
    codec_quality: str = "2",
    output_format: str = "mp3",
) -> None:
    """Remove silence from beginning and end of audio file.

    Args:
        input_path: Path to input audio file
        output_codec: FFmpeg audio codec (libmp3lame, libvorbis, etc.)
        codec_quality: Codec quality parameter (-q:a for VBR)
        output_format: Output file format extension

    Raises:
        Exception: If trimming fails (non-fatal, original file preserved)

    Note:
        Replaces original file with trimmed version on success.
        Original preserved if trimming fails.
    """
    temp_path = input_path.with_suffix(f".trimmed.{output_format}")

    try:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-i",
            str(input_path),
            "-af",
            "silenceremove=start_periods=1:start_duration=1:start_threshold=-50dB:stop_periods=1:stop_duration=2:stop_threshold=-50dB",
            "-c:a",
            output_codec,
            "-q:a",
            codec_quality,
            str(temp_path),
            "-y",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            logger.warning(f"Failed to trim silence from {input_path.name}: {stderr.decode()}")
            raise RuntimeError(f"FFmpeg failed with return code {process.returncode}")

        await asyncio.to_thread(temp_path.replace, input_path)
        logger.info(f"Trimmed silence from {input_path.name}")

    except Exception as e:
        logger.warning(f"Failed to trim silence from {input_path.name}: {e}")
        if temp_path.exists():
            await asyncio.to_thread(temp_path.unlink)
        raise


async def get_duration(filepath: Path) -> float:
    """Get audio file duration in seconds using ffprobe.

    Args:
        filepath: Path to audio file

    Returns:
        Duration in seconds

    Raises:
        RuntimeError: If ffprobe fails
    """
    process = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(filepath),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10.0)

    if process.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {stderr.decode()}")

    return float(stdout.decode().strip())


async def get_audio_codec(filepath: Path) -> str:
    """Get the codec name of the first audio stream using ffprobe.

    Args:
        filepath: Path to audio file

    Returns:
        Codec name such as "mp3" or "pcm_s16le", empty if the file has no audio stream

    Raises:
        RuntimeError: If ffprobe fails
    """
    process = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(filepath),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10.0)

    if process.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {stderr.decode()}")

    return stdout.decode().strip()


async def ensure_mp3(filepath: Path, max_duration_seconds: int) -> None:
    """Transcode the file to MP3 in place unless its audio already is MP3.

    MPD picks its decoder from the .mp3 suffix every queued file gets, so anything else would not play.

    Args:
        filepath: Path to audio file
        max_duration_seconds: Longest audio we agree to transcode

    Raises:
        ValueError: If the file has no audio stream or is longer than max_duration_seconds
        RuntimeError: If ffprobe or ffmpeg fails or times out
    """
    codec = await get_audio_codec(filepath)
    if codec == "mp3":
        return
    if not codec:
        raise ValueError("File has no audio stream")

    duration = await get_duration(filepath)
    if duration > max_duration_seconds:
        raise ValueError(
            f"Audio in {codec} needs transcoding and is {duration / 60:.1f} min long, "
            f"the limit is {max_duration_seconds / 60:.0f} min"
        )

    temp_path = filepath.with_name(f"{filepath.name}.transcoded.mp3")
    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(filepath),
        "-vn",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "2",
        str(temp_path),
        "-y",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=TRANSCODE_TIMEOUT_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()
        temp_path.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg took longer than {TRANSCODE_TIMEOUT_SECONDS:.0f}s to transcode {filepath.name}")

    if process.returncode != 0:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed to transcode {filepath.name}: {stderr.decode()}")

    await asyncio.to_thread(temp_path.replace, filepath)
    logger.info(f"Transcoded {filepath.name} from {codec} to mp3")
