"""Read local audio for import, playback and waveform analysis."""

from array import array
import math
import re
import subprocess
import sys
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


def _db_to_peak(db: float) -> int:
    if not math.isfinite(db):
        return 0
    return max(0, min(1000, round(min(1.0, 10 ** (db / 20)) * 1000)))


def _waveform_peaks_pcm(ffmpeg, source, track, start_ms, duration_ms, bin_count):
    sample_rate = 4000
    duration_sec = f"{max(0.05, duration_ms / 1000):.3f}"
    result = subprocess.run(
        [*audio_input(ffmpeg, source, start_ms=start_ms, track=track),
         "-t", duration_sec, "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1"],
        capture_output=True, check=True, timeout=90,
    )
    raw = result.stdout
    usable = len(raw) - (len(raw) % 2)
    if usable <= 0:
        raise ValueError("No decoded audio is present in the interval.")
    samples = array("h")
    samples.frombytes(raw[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    total = len(samples)
    peaks = []
    for i in range(bin_count):
        first = (i * total) // bin_count
        last = max(first + 1, ((i + 1) * total) // bin_count)
        chunk = samples[first:last]
        if not chunk:
            peaks.append(0)
            continue
        peak_amp = max(abs(min(chunk)), abs(max(chunk)))
        peaks.append(min(1000, round(peak_amp * 1000 / 32768)))
    return peaks


def waveform_peaks(ffmpeg, source, track, start_ms, duration_ms):
    if duration_ms <= 0:
        raise ValueError("The audio interval is empty.")
    # Keep the payload bounded even for full-length projects.
    sample_rate = 8000
    sample_count = duration_ms * sample_rate // 1000
    bin_count = min(720, (duration_ms + 19) // 20)
    bucket = max(1, (sample_count + bin_count - 1) // bin_count)
    key = "lavfi.astats.Overall.Peak_level"
    filters = (f"aresample={sample_rate},atrim=end_sample={sample_count},asetnsamples=n={bucket}:p=0,"
               f"astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
               f"ametadata=mode=print:key={key}:file='pipe\\:1'")
    try:
        result = subprocess.run([*audio_input(ffmpeg, source, start_ms=start_ms, track=track),
                                 "-af", filters, "-f", "null", "-"],
                                capture_output=True, check=True, timeout=90,
                                text=True, encoding="utf-8", errors="replace")
        levels = [float(line.split("=", 1)[1]) for line in result.stdout.splitlines()
                  if line.startswith(key + "=")]
        if levels:
            peaks = [_db_to_peak(db) for db in levels[:bin_count]]
            peaks.extend([0] * (bin_count - len(peaks)))
            return peaks
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return _waveform_peaks_pcm(ffmpeg, source, track, start_ms, duration_ms, bin_count)
