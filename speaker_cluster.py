"""Lightweight offline acoustic speaker clustering assistant for 2-speaker (or small-cast) audio dramas.

Uses only FFmpeg (16 kHz mono PCM decode) and NumPy:
  - Energy-gated voice activity framing (25 ms Hamming window, 10 ms hop)
  - Autocorrelation pitch (F0 in 75-380 Hz) median & IQR (strong speaker cue)
  - 24-band Log-Mel filterbank -> 13 MFCCs (mean + std)
  - Spectral centroid & flatness
  - Standardized multi-start K-means++ clustering with cosine/Euclidean margin confidence

Outputs candidate speaker groups ("说话人 A", "说话人 B", ...), sample cues for quick
audition, and per-cue confidence scores. Never overwrites manual speaker labels automatically.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

import numpy as np

SAMPLE_RATE = 16_000
FRAME_LEN = 400   # 25 ms at 16 kHz
HOP_LEN = 160     # 10 ms at 16 kHz
N_FFT = 512
N_MELS = 24
N_MFCC = 13
MIN_VOICED_FRAMES = 6
LABELS = ("说话人 A", "说话人 B", "说话人 C", "说话人 D")


def decode_audio_window(ffmpeg: Path | str, media: Path | str, track: int,
                        start_ms: int, duration_ms: int) -> np.ndarray:
    """Decode [start_ms, start_ms + duration_ms] of the specified audio track to 16 kHz float32 mono."""
    with TemporaryDirectory(prefix="spk-pcm-") as tmp:
        wav_path = Path(tmp) / "audio.wav"
        cmd = [
            str(ffmpeg), "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0, start_ms) / 1000.0:.3f}",
            "-t", f"{max(100, duration_ms) / 1000.0:.3f}",
            "-i", str(media),
            "-map", f"0:a:{track}",
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
            str(wav_path),
        ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=180)
        with wave.open(str(wav_path), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _mel_filterbank() -> np.ndarray:
    f_min, f_max = 80.0, 7600.0
    mel_min = 2595.0 * np.log10(1.0 + f_min / 700.0)
    mel_max = 2595.0 * np.log10(1.0 + f_max / 700.0)
    mels = np.linspace(mel_min, mel_max, N_MELS + 2)
    hz = 700.0 * (10.0 ** (mels / 2595.0) - 1.0)
    bins = np.floor((N_FFT + 1) * hz / SAMPLE_RATE).astype(int)
    fb = np.zeros((N_MELS, N_FFT // 2 + 1), dtype=np.float64)
    for m in range(1, N_MELS + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            fb[m - 1, left:center] = (np.arange(left, center) - left) / (center - left)
        if right > center:
            fb[m - 1, center:right] = (right - np.arange(center, right)) / (right - center)
    return fb


def _dct_matrix() -> np.ndarray:
    n = np.arange(N_MELS, dtype=np.float64)
    k = np.arange(N_MFCC, dtype=np.float64)[:, None]
    return np.cos(np.pi / N_MELS * (n + 0.5) * k)


_MEL_FB = _mel_filterbank()
_DCT = _dct_matrix()
_HAMMING = np.hamming(FRAME_LEN).astype(np.float64)
_FREQS = np.fft.rfftfreq(N_FFT, d=1.0 / SAMPLE_RATE)


def extract_cue_features(samples: np.ndarray) -> tuple[np.ndarray | None, dict]:
    """Return (feature_vector, quality_meta) for one cue's 16 kHz float32 audio slice."""
    if samples.size < FRAME_LEN:
        return None, {"voiced_frames": 0, "duration_ms": int(samples.size * 1000 / SAMPLE_RATE)}
    n_frames = 1 + (samples.size - FRAME_LEN) // HOP_LEN
    if n_frames < MIN_VOICED_FRAMES:
        return None, {"voiced_frames": 0, "duration_ms": int(samples.size * 1000 / SAMPLE_RATE)}

    # Build framed matrix (n_frames, FRAME_LEN)
    idx = np.arange(FRAME_LEN)[None, :] + np.arange(n_frames)[:, None] * HOP_LEN
    frames = samples[idx].astype(np.float64)
    frames -= frames.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    peak_rms = float(np.max(rms))
    if peak_rms < 1e-4:
        return None, {"voiced_frames": 0, "duration_ms": int(samples.size * 1000 / SAMPLE_RATE)}

    # Keep active speech frames (top energy frames above 15% of cue peak RMS)
    thresh = max(peak_rms * 0.15, 0.002)
    active = frames[rms >= thresh]
    if active.shape[0] < MIN_VOICED_FRAMES:
        top_k = min(active.shape[0] if active.shape[0] else n_frames, MIN_VOICED_FRAMES)
        order = np.argsort(rms)[-top_k:]
        active = frames[order]
    voiced_count = int(active.shape[0])

    # Pre-emphasis + Hamming window + power spectrum
    emph = np.concatenate([active[:, :1], active[:, 1:] - 0.97 * active[:, :-1]], axis=1)
    windowed = emph * _HAMMING[None, :]
    spec = np.fft.rfft(windowed, n=N_FFT, axis=1)
    power = (spec.real ** 2 + spec.imag ** 2) / N_FFT

    # Log-Mel + MFCC (drop c0 energy, keep c1..c12 mean + std)
    mel_e = np.maximum(power @ _MEL_FB.T, 1e-10)
    log_mel = np.log(mel_e)
    mfcc = log_mel @ _DCT.T
    mfcc_body = mfcc[:, 1:]  # (T, 12)
    mfcc_mean = mfcc_body.mean(axis=0)
    mfcc_std = mfcc_body.std(axis=0)

    # Spectral centroid (Hz)
    mag = np.sqrt(power + 1e-12)
    centroid = float(np.mean(np.sum(mag * _FREQS[None, :], axis=1) / np.sum(mag, axis=1)))

    # Autocorrelation pitch (F0 in 75..380 Hz -> lag 42..213 at 16 kHz)
    lag_min, lag_max = SAMPLE_RATE // 380, SAMPLE_RATE // 75
    f0_vals = []
    for fr in active:
        ac = np.correlate(fr, fr, mode="full")[FRAME_LEN - 1:]
        if ac[0] <= 1e-8:
            continue
        seg = ac[lag_min:lag_max + 1]
        best = int(np.argmax(seg))
        ratio = float(seg[best] / ac[0])
        if ratio >= 0.32:
            f0_vals.append(SAMPLE_RATE / (lag_min + best))
    if f0_vals:
        f0_arr = np.array(f0_vals, dtype=np.float64)
        log_f0_med = float(np.log2(np.median(f0_arr)))
        log_f0_iqr = float(np.log2(np.percentile(f0_arr, 75)) - np.log2(np.percentile(f0_arr, 25)))
        voiced_ratio = len(f0_vals) / max(1, voiced_count)
    else:
        log_f0_med = 0.0
        log_f0_iqr = 0.0
        voiced_ratio = 0.0

    # Emphasize pitch (2.2x) and lower MFCCs (vocal tract timbre) for speaker separation
    vec = np.concatenate([
        mfcc_mean,
        mfcc_std * 0.5,
        np.array([centroid / 1000.0, log_f0_med * 2.2, log_f0_iqr * 0.6], dtype=np.float64),
    ])
    return vec, {
        "voiced_frames": voiced_count,
        "voiced_ratio": round(voiced_ratio, 3),
        "f0_hz": round(float(np.median(f0_vals)), 1) if f0_vals else None,
        "duration_ms": int(samples.size * 1000 / SAMPLE_RATE),
    }


def _kmeans_deterministic(X: np.ndarray, k: int, restarts: int = 12, max_iter: int = 40) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic multi-start k-means++ returning (labels, centroids)."""
    n, d = X.shape
    k = max(1, min(k, n))
    if k == 1:
        return np.zeros(n, dtype=int), X.mean(axis=0, keepdims=True)

    best_inertia = float("inf")
    best_labels = np.zeros(n, dtype=int)
    best_centers = X[:k].copy()

    for seed in range(restarts):
        rng = np.random.default_rng(42 + seed * 17)
        # k-means++ initialization
        centers = np.empty((k, d), dtype=np.float64)
        first_idx = int(rng.integers(0, n))
        centers[0] = X[first_idx]
        for c in range(1, k):
            dists = np.min(np.sum((X[:, None, :] - centers[None, :c, :]) ** 2, axis=2), axis=1)
            total = float(dists.sum())
            if total <= 1e-12:
                centers[c] = X[int(rng.integers(0, n))]
            else:
                probs = dists / total
                centers[c] = X[int(rng.choice(n, p=probs))]

        labels = np.zeros(n, dtype=int)
        for _ in range(max_iter):
            sq = np.sum((X[:, None, :] - centers[None, :, :]) ** 2, axis=2)
            new_labels = np.argmin(sq, axis=1)
            if np.array_equal(new_labels, labels):
                break
            labels = new_labels
            for c in range(k):
                members = X[labels == c]
                if members.shape[0] > 0:
                    centers[c] = members.mean(axis=0)
        sq = np.sum((X[:, None, :] - centers[None, :, :]) ** 2, axis=2)
        inertia = float(np.sum(sq[np.arange(n), labels]))
        if inertia < best_inertia:
            best_inertia = inertia
            best_labels = labels.copy()
            best_centers = centers.copy()
    return best_labels, best_centers


def cluster_cues_from_samples(samples: np.ndarray, origin_ms: int, rows: list[dict],
                              *, n_speakers: int = 2) -> dict:
    """Cluster subtitle cues into n_speakers candidate groups from decoded 16 kHz mono samples."""
    n_speakers = max(2, min(len(LABELS), int(n_speakers)))
    valid_indices = []
    vectors = []
    metas = []
    for idx, row in enumerate(rows):
        s_off = max(0, int((row["start_ms"] - origin_ms) * SAMPLE_RATE / 1000))
        e_off = min(samples.size, int((row["end_ms"] - origin_ms) * SAMPLE_RATE / 1000))
        vec, meta = extract_cue_features(samples[s_off:e_off])
        metas.append(meta)
        if vec is not None:
            valid_indices.append(idx)
            vectors.append(vec)

    if len(valid_indices) < 2:
        return {
            "schema": 1,
            "speakers_requested": n_speakers,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "groups": [],
            "assignments": {},
            "low_confidence_count": len(rows),
        }

    raw_X = np.vstack(vectors)
    # Standardize features (zero mean, unit variance) and fill missing pitch (0) with column mean
    f0_col = raw_X.shape[1] - 2
    valid_f0 = raw_X[:, f0_col] > 0
    if np.any(valid_f0):
        raw_X[~valid_f0, f0_col] = float(np.mean(raw_X[valid_f0, f0_col]))
    mean = raw_X.mean(axis=0)
    std = raw_X.std(axis=0)
    std[std < 1e-6] = 1.0
    X = (raw_X - mean) / std
    # Keep extra weight on pitch after standardization
    X[:, f0_col] *= 1.8

    effective_k = min(n_speakers, len(valid_indices))
    raw_labels, centers = _kmeans_deterministic(X, effective_k)

    # Order clusters deterministically by earliest first appearance in the audio
    first_pos = {}
    for pos, lbl in enumerate(raw_labels):
        if int(lbl) not in first_pos:
            first_pos[int(lbl)] = pos
    ordered_old = sorted(first_pos.keys(), key=lambda c: first_pos[c])
    remap = {old: new for new, old in enumerate(ordered_old)}
    labels = np.array([remap[int(c)] for c in raw_labels], dtype=int)
    ordered_centers = np.vstack([centers[old] for old in ordered_old])

    # Compute per-cue confidence margin: (d_second - d_best) / (d_second + 1e-6)
    dists = np.sqrt(np.sum((X[:, None, :] - ordered_centers[None, :, :]) ** 2, axis=2))
    assignments = {}
    group_members: dict[int, list[tuple[int, float, int]]] = {c: [] for c in range(len(ordered_old))}

    for local_i, row_idx in enumerate(valid_indices):
        row = rows[row_idx]
        c = int(labels[local_i])
        d_sorted = np.sort(dists[local_i])
        d_best = float(d_sorted[0])
        d_second = float(d_sorted[1]) if d_sorted.size > 1 else d_best + 1.0
        margin = (d_second - d_best) / max(d_second, 1e-6)
        score = round(min(0.99, max(0.05, 0.45 + margin * 1.1)), 2)
        dur = int(row["end_ms"] - row["start_ms"])
        low_conf = bool(dur < 500 or margin < 0.08 or metas[row_idx]["voiced_frames"] < 12)
        assignments[row["id"]] = {
            "cluster": LABELS[c],
            "score": score,
            "low_confidence": low_conf,
            "f0_hz": metas[row_idx].get("f0_hz"),
        }
        group_members[c].append((row_idx, score, dur))

    # Assign any ultra-short/unvoiced cues to nearest temporal neighbor as low_confidence
    for idx, row in enumerate(rows):
        if row["id"] in assignments:
            continue
        nearest = min(valid_indices, key=lambda vi: abs(rows[vi]["start_ms"] - row["start_ms"]))
        fallback_cluster = assignments[rows[nearest]["id"]]["cluster"]
        assignments[row["id"]] = {
            "cluster": fallback_cluster,
            "score": 0.25,
            "low_confidence": True,
            "f0_hz": None,
        }
        c_idx = LABELS.index(fallback_cluster)
        group_members[c_idx].append((idx, 0.25, int(row["end_ms"] - row["start_ms"])))

    groups = []
    for c in range(len(ordered_old)):
        members = group_members[c]
        # Pick up to 3 clearest, medium-to-long representative sample cues for audition
        ranked = sorted(
            members,
            key=lambda item: (item[1], min(item[2], 4500)),
            reverse=True,
        )
        sample_cues = []
        for row_idx, sc, _dur in ranked[:3]:
            r = rows[row_idx]
            sample_cues.append({
                "id": r["id"],
                "start_ms": r["start_ms"],
                "end_ms": r["end_ms"],
                "ja": r.get("ja", ""),
                "zh": r.get("zh", ""),
                "score": sc,
            })
        f0_list = [assignments[rows[ri]["id"]]["f0_hz"] for ri, _, _ in members if assignments[rows[ri]["id"]]["f0_hz"]]
        groups.append({
            "cluster": LABELS[c],
            "count": len(members),
            "median_f0_hz": round(float(np.median(f0_list)), 1) if f0_list else None,
            "cue_ids": [rows[ri]["id"] for ri, _, _ in sorted(members, key=lambda m: m[0])],
            "sample_cues": sample_cues,
        })

    low_count = sum(1 for a in assignments.values() if a["low_confidence"])
    return {
        "schema": 1,
        "speakers_requested": n_speakers,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "groups": groups,
        "assignments": assignments,
        "low_confidence_count": low_count,
    }


def cluster_project(ffmpeg: Path | str, media: Path | str, track: int,
                    source: dict, rows: list[dict], *, n_speakers: int = 2) -> dict:
    """Decode audio window and cluster subtitle cues into candidate speaker groups."""
    samples = decode_audio_window(ffmpeg, media, track, source["start_ms"], source["duration_ms"])
    return cluster_cues_from_samples(samples, source["start_ms"], rows, n_speakers=n_speakers)
