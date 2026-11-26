"""Read local audio for import, playback and waveform analysis."""

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def audio_input(ffmpeg, source, *, start_ms=None, track=0):
    seek = ["-ss", f"{start_ms / 1000:.3f}"] if start_ms is not None else []
    return [ffmpeg, "-nostdin", "-loglevel", "error", *seek,
            "-protocol_whitelist", "file", "-i", str(source),
            "-map", f"0:a:{track}", "-vn", "-sn", "-dn"]


def can_decode(ffmpeg, source):
    try:
        result = subprocess.run([*audio_input(ffmpeg, source), "-frames:a", "1",
                                 "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
                                capture_output=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and bool(result.stdout)


def duration_seconds(ffmpeg, source):
    # The FFmpeg build need not include ffprobe. Reading the input header does not decode the file.
    result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-protocol_whitelist", "file", "-i", str(source)],
                            capture_output=True, timeout=8)
    match = re.search(rb"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)", result.stderr)
    if not match:
        raise ValueError("无法读取音频时长。可以手动填写处理范围。")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def prepare_preview(ffmpeg, source, destination, *, track=0):
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="preview-", dir=destination.parent) as temp:
        draft = Path(temp) / destination.name
        subprocess.run([*audio_input(ffmpeg, source, track=track), "-c:a", "aac", "-b:a", "128k",
                        "-ac", "2", "-movflags", "+faststart", str(draft)],
                       capture_output=True, check=True, timeout=300)
        draft.replace(destination)


def waveform_peaks(ffmpeg, source, track, start_ms, duration_ms):
    if duration_ms <= 0:
        raise ValueError("The audio interval is empty.")
    # Keep the payload bounded even for full-length projects.
    sample_rate = 8000
    sample_count = duration_ms * sample_rate // 1000
    bin_count = min(720, (duration_ms + 19) // 20)
    bucket = (sample_count + bin_count - 1) // bin_count
    key = "lavfi.astats.Overall.Peak_level"
    filters = (f"aresample={sample_rate},atrim=end_sample={sample_count},asetnsamples=n={bucket}:p=0,"
               f"astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
               f"ametadata=mode=print:key={key}:file='pipe\\:1'")
    result = subprocess.run([*audio_input(ffmpeg, source, start_ms=start_ms, track=track),
                             "-af", filters, "-f", "null", "-"],
                            capture_output=True, check=True, timeout=90, text=True)
    levels = [float(line.split("=", 1)[1]) for line in result.stdout.splitlines()
              if line.startswith(key + "=")]
    if not levels:
        raise ValueError("No decoded audio is present in the interval.")
    peaks = [round(min(1.0, 10 ** (db / 20)) * 1000) for db in levels[:bin_count]]
    peaks.extend([0] * (bin_count - len(peaks)))
    return peaks
