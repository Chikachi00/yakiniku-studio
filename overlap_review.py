"""Find local speech-overlap intervals with the pyannote 3.0 ONNX export."""

import numpy as np


SAMPLE_RATE = 16000
WINDOW_SAMPLES = 10 * SAMPLE_RATE
FRAME_STEP = 270
FRAME_CENTER = 495
WINDOW_STRIDE = (5 * SAMPLE_RATE // FRAME_STEP) * FRAME_STEP


def overlap_regions(scores, origin_ms, duration_ms):
    edges = np.flatnonzero(np.diff(np.r_[False, scores >= 0.60, False]))
    for first, stop in zip(edges[::2], edges[1::2]):
        if (stop - first) * FRAME_STEP * 4 < SAMPLE_RATE:
            continue
        left = FRAME_CENTER + (int(first) - 0.5) * FRAME_STEP
        right = FRAME_CENTER + (int(stop) - 0.5) * FRAME_STEP
        start = max(0, round(left * 1000 / SAMPLE_RATE))
        end = min(duration_ms, round(right * 1000 / SAMPLE_RATE))
        if end > start:
            yield dict(start_ms=origin_ms + start, end_ms=origin_ms + end,
                       score=round(float(np.max(scores[first:stop])), 3))


def overlap_scores(audio, session):
    frames = max(0, (audio.size - 1 - FRAME_CENTER) // FRAME_STEP + 1)
    sums = np.zeros(frames, dtype=np.float32)
    weights = np.zeros_like(sums)
    input_name = session.get_inputs()[0].name
    for start in range(0, audio.size, WINDOW_STRIDE):
        chunk = audio[start:start + WINDOW_SAMPLES]
        pad = WINDOW_SAMPLES - chunk.size
        if pad:
            chunk = np.pad(chunk, (0, pad))
        scores = session.run(None, {input_name: chunk[None, None, :]})[0][0]
        if scores.ndim != 2 or scores.shape[1] != 7:
            raise ValueError("Expected the 7-class pyannote segmentation 3.0 model")
        first = start // FRAME_STEP
        count = min(len(scores), frames - first)
        if count > 0:
            # The last three powerset classes each represent a pair of speakers.
            probabilities = np.exp(scores[:count, 4:]).sum(axis=1)
            centers = FRAME_CENTER + np.arange(count) * FRAME_STEP
            edge_weight = np.minimum(1, np.minimum(centers, WINDOW_SAMPLES - centers) / (2 * SAMPLE_RATE))
            sums[first:first + count] += probabilities * edge_weight
            weights[first:first + count] += edge_weight
        if start + WINDOW_SAMPLES >= audio.size:
            break
    return np.divide(sums, weights, out=sums, where=weights > 0)


def detect_overlaps(audio, model_path, origin_ms, threads):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])
    metadata = session.get_modelmeta().custom_metadata_map
    if metadata.get("model_type") != "pyannote-segmentation-3.0":
        raise ValueError("--overlap-model must use the sherpa-onnx pyannote segmentation 3.0 export")
    scores = overlap_scores(audio, session)
    return list(overlap_regions(scores, origin_ms, round(audio.size * 1000 / SAMPLE_RATE)))
