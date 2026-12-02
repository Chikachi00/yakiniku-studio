"""Offline vocal separation for Live ASR using UVR MDX-Net ONNX + NumPy + FFmpeg.

Zero PyTorch / SciPy / Librosa dependencies: uses pure NumPy STFT/iSTFT
(matching PyTorch's center=True, pad_mode="reflect", periodic Hann window),
onnxruntime for MDX-Net inference, and FFmpeg for 44.1 kHz stereo decode and
anti-aliased 16 kHz mono resampling.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess


MODEL_FILENAME = "UVR-MDX-NET-Voc_FT.onnx"
SAMPLE_RATE = 44100
DEFAULT_N_FFT = 7680
DEFAULT_HOP = 1024
DEFAULT_DIM_F = 3072
DEFAULT_DIM_T = 256
MIN_MODEL_BYTES = 10 * 1024 * 1024


def default_model_path(cache: Path) -> Path:
    return Path(cache) / "models" / "vocal-sep" / MODEL_FILENAME


def is_installed(cache: Path) -> bool:
    path = default_model_path(cache)
    return path.is_file() and path.stat().st_size > MIN_MODEL_BYTES


def create_session(model_path: Path, *, threads: int = 6):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, min(os.cpu_count() or 4, int(threads or 4)))
    opts.inter_op_num_threads = 1
    available = ort.get_available_providers()
    providers = (
        ["CUDAExecutionProvider", "CPUExecutionProvider"]
        if "CUDAExecutionProvider" in available
        else ["CPUExecutionProvider"]
    )
    return ort.InferenceSession(str(model_path), sess_options=opts, providers=providers)


def _periodic_hann(n_fft: int):
    """Periodic Hann window matching torch.hann_window(n_fft, periodic=True)."""
    import numpy as np

    return np.hanning(n_fft + 1)[:-1].astype(np.float32)


def stft_chunk(
    stereo,
    *,
    n_fft: int = DEFAULT_N_FFT,
    hop: int = DEFAULT_HOP,
    dim_f: int = DEFAULT_DIM_F,
):
    """Compute MDX-Net STFT tensor of shape (1, 4, dim_f, dim_t) float32.

    stereo: float32 array of shape (2, chunk_size), where chunk_size = hop * (dim_t - 1).
    """
    import numpy as np

    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] != 2:
        raise ValueError(f"Expected stereo shape (2, N), got {arr.shape}")
    pad = n_fft // 2
    padded = np.pad(arr, ((0, 0), (pad, pad)), mode="reflect")
    window = _periodic_hann(n_fft)
    # sliding_window_view over time axis -> (2, num_positions, n_fft), step by hop -> (2, dim_t, n_fft)
    frames = np.lib.stride_tricks.sliding_window_view(padded, window_shape=n_fft, axis=1)[:, ::hop, :]
    windowed = frames * window[np.newaxis, np.newaxis, :]
    # rfft over last axis -> (2, dim_t, n_fft // 2 + 1)
    spec = np.fft.rfft(windowed, n=n_fft, axis=-1)
    # transpose to (2, freq, time) and keep first dim_f bins
    spec = np.transpose(spec, (0, 2, 1))[:, :dim_f, :]
    out = np.empty((1, 4, dim_f, spec.shape[2]), dtype=np.float32)
    out[0, 0] = spec[0].real
    out[0, 1] = spec[0].imag
    out[0, 2] = spec[1].real
    out[0, 3] = spec[1].imag
    return out


def istft_chunk(
    spec,
    *,
    n_fft: int = DEFAULT_N_FFT,
    hop: int = DEFAULT_HOP,
    chunk_size: int,
):
    """Invert MDX-Net STFT tensor (1, 4, dim_f, dim_t) back to stereo (2, chunk_size) float32."""
    import numpy as np

    arr = np.asarray(spec, dtype=np.float32)
    if arr.ndim != 4 or arr.shape[0] != 1 or arr.shape[1] != 4:
        raise ValueError(f"Expected spec shape (1, 4, dim_f, dim_t), got {arr.shape}")
    dim_f = arr.shape[2]
    dim_t = arr.shape[3]
    n_bins = n_fft // 2 + 1

    full_spec = np.zeros((2, n_bins, dim_t), dtype=np.complex64)
    full_spec[0, :dim_f, :] = arr[0, 0] + 1j * arr[0, 1]
    full_spec[1, :dim_f, :] = arr[0, 2] + 1j * arr[0, 3]

    # irfft expects (..., freq) -> transpose to (2, dim_t, n_bins)
    frames = np.fft.irfft(np.transpose(full_spec, (0, 2, 1)), n=n_fft, axis=-1).astype(np.float32)
    window = _periodic_hann(n_fft)
    win_sq = window * window

    pad = n_fft // 2
    total_len = (dim_t - 1) * hop + n_fft
    out = np.zeros((2, total_len), dtype=np.float32)
    win_sum = np.zeros(total_len, dtype=np.float32)
    for t in range(dim_t):
        start = t * hop
        end = start + n_fft
        out[:, start:end] += frames[:, t, :] * window[np.newaxis, :]
        win_sum[start:end] += win_sq

    out /= np.maximum(win_sum, 1e-8)[np.newaxis, :]
    return out[:, pad : pad + chunk_size].copy()


def separate_stereo_array(
    stereo,
    session,
    *,
    n_fft: int | None = None,
    hop: int = DEFAULT_HOP,
):
    """Run chunked MDX-Net vocal separation on stereo 44.1 kHz float32 array (2, N)."""
    import numpy as np

    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] != 2:
        raise ValueError(f"Expected stereo shape (2, N), got {arr.shape}")
    total_samples = arr.shape[1]
    if total_samples == 0:
        return np.zeros((2, 0), dtype=np.float32)

    input_meta = session.get_inputs()[0]
    input_name = input_meta.name
    shape = list(getattr(input_meta, "shape", []) or [])
    dim_f = int(shape[2]) if len(shape) >= 3 and isinstance(shape[2], int) else DEFAULT_DIM_F
    dim_t = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else DEFAULT_DIM_T
    if n_fft is None:
        n_fft = 7680 if dim_f == 3072 else 6144

    chunk_size = hop * (dim_t - 1)
    trim = n_fft // 2
    gen_size = chunk_size - 2 * trim
    if gen_size <= 0:
        raise ValueError(f"Invalid MDX-Net chunk geometry: chunk_size={chunk_size}, trim={trim}")

    n_chunks = (total_samples + gen_size - 1) // gen_size
    padded_len = n_chunks * gen_size + 2 * trim
    right_pad = padded_len - trim - total_samples
    padded = np.pad(arr, ((0, 0), (trim, right_pad)), mode="constant")

    pieces = []
    for idx in range(n_chunks):
        pos = idx * gen_size
        chunk = padded[:, pos : pos + chunk_size]
        spec_in = stft_chunk(chunk, n_fft=n_fft, hop=hop, dim_f=dim_f)
        spec_out = session.run(None, {input_name: spec_in})[0]
        wave_out = istft_chunk(spec_out, n_fft=n_fft, hop=hop, chunk_size=chunk_size)
        pieces.append(wave_out[:, trim : trim + gen_size])

    merged = np.concatenate(pieces, axis=1)[:, :total_samples]
    return np.clip(merged, -1.0, 1.0).astype(np.float32, copy=False)


def decode_stereo_44k(
    ffmpeg: str,
    media: Path,
    track: int = 0,
    start: float = 0.0,
    duration: float | None = None,
):
    """Decode media audio segment to stereo 44.1 kHz float32 array of shape (2, N)."""
    import numpy as np

    cmd = [ffmpeg, "-nostdin", "-loglevel", "error"]
    if start > 0:
        cmd.extend(["-ss", str(start)])
    if duration is not None:
        cmd.extend(["-t", str(duration)])
    cmd.extend(["-i", str(media), "-map", f"0:a:{track}", "-ac", "2", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"])
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    if not raw:
        return np.zeros((2, 0), dtype=np.float32)
    flat = np.frombuffer(raw, dtype="<f4")
    usable = (flat.size // 2) * 2
    if usable == 0:
        return np.zeros((2, 0), dtype=np.float32)
    return flat[:usable].reshape(-1, 2).T.copy()


def resample_to_16k_mono(ffmpeg: str, stereo_44k):
    """Resample stereo 44.1 kHz float32 (2, N) to 16 kHz mono float32 (M,) via FFmpeg libswresample."""
    import numpy as np

    arr = np.asarray(stereo_44k, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] != 2 or arr.shape[1] == 0:
        return np.zeros(0, dtype=np.float32)
    interleaved = np.ascontiguousarray(arr.T, dtype="<f4").tobytes()
    cmd = [
        ffmpeg, "-nostdin", "-loglevel", "error",
        "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "2", "-i", "pipe:0",
        "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ]
    raw = subprocess.run(cmd, input=interleaved, capture_output=True, check=True).stdout
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype="<f4").copy()


def separate_samples_16k(
    ffmpeg: str,
    media: Path,
    track: int,
    start: float,
    duration: float | None,
    model_path: Path,
    *,
    session=None,
    threads: int = 6,
):
    """Decode audio segment, separate vocals via MDX-Net ONNX, and return 16 kHz mono float32 for ASR."""
    import numpy as np

    stereo = decode_stereo_44k(ffmpeg, media, track=track, start=start, duration=duration)
    if stereo.shape[1] == 0:
        return np.zeros(0, dtype=np.float32)
    sess = session if session is not None else create_session(Path(model_path), threads=threads)
    vocals = separate_stereo_array(stereo, sess)
    return resample_to_16k_mono(ffmpeg, vocals)
