import unittest

import numpy as np

import speaker_cluster


def synth_voice(f0_hz: float, duration_s: float, *, formant_boost: float = 1.0) -> np.ndarray:
    """Synthesize a harmonic voice-like signal with distinct fundamental frequency and spectral tilt."""
    t = np.arange(int(speaker_cluster.SAMPLE_RATE * duration_s), dtype=np.float64) / speaker_cluster.SAMPLE_RATE
    sig = np.zeros_like(t)
    for k in range(1, 10):
        amp = (1.0 / (k ** formant_boost))
        sig += amp * np.sin(2.0 * np.pi * (f0_hz * k) * t)
    # Mild amplitude envelope
    env = 0.6 + 0.4 * np.sin(2.0 * np.pi * 3.0 * t)
    sig = sig * env
    sig = sig / (np.max(np.abs(sig)) + 1e-9) * 0.45
    return sig.astype(np.float32)


class SpeakerClusterTests(unittest.TestCase):
    def test_separates_two_distinct_synthetic_speakers_accurately(self):
        # Build a 12-second audio track alternating Speaker 1 (125 Hz, bass) and Speaker 2 (235 Hz, bright)
        sr = speaker_cluster.SAMPLE_RATE
        total = np.zeros(sr * 12, dtype=np.float32)
        rows = []
        truth = {}
        pattern = [
            ("u0001", 0, 1500, 125.0, 1.35, "A"),
            ("u0002", 1600, 3100, 235.0, 0.75, "B"),
            ("u0003", 3200, 4800, 130.0, 1.30, "A"),
            ("u0004", 5000, 6600, 240.0, 0.70, "B"),
            ("u0005", 6800, 8400, 120.0, 1.40, "A"),
            ("u0006", 8600, 10200, 230.0, 0.80, "B"),
        ]
        for cid, s_ms, e_ms, f0, tilt, spk in pattern:
            seg = synth_voice(f0, (e_ms - s_ms) / 1000.0, formant_boost=tilt)
            s_i = int(s_ms * sr / 1000)
            total[s_i:s_i + seg.size] = seg
            rows.append({"id": cid, "start_ms": s_ms, "end_ms": e_ms, "ja": f"台词 {cid}", "zh": f"译文 {cid}"})
            truth[cid] = spk

        result = speaker_cluster.cluster_cues_from_samples(total, 0, rows, n_speakers=2)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(len(result["assignments"]), 6)
        # First-appearance ordering: u0001 -> 说话人 A, u0002 -> 说话人 B
        expected_map = {"A": "说话人 A", "B": "说话人 B"}
        for cid, spk in truth.items():
            self.assertEqual(result["assignments"][cid]["cluster"], expected_map[spk])
            self.assertFalse(result["assignments"][cid]["low_confidence"])
        # Sample cues populated for audition
        for grp in result["groups"]:
            self.assertEqual(grp["count"], 3)
            self.assertGreaterEqual(len(grp["sample_cues"]), 1)
            self.assertIsNotNone(grp["median_f0_hz"])

    def test_handles_ultra_short_silent_cue_gracefully_as_low_confidence(self):
        sr = speaker_cluster.SAMPLE_RATE
        total = np.zeros(sr * 6, dtype=np.float32)
        total[0:sr * 2] = synth_voice(125.0, 2.0, formant_boost=1.3)
        total[sr * 3:sr * 5] = synth_voice(240.0, 2.0, formant_boost=0.7)
        rows = [
            {"id": "u0001", "start_ms": 0, "end_ms": 2000, "ja": "甲", "zh": "甲"},
            {"id": "u0002", "start_ms": 2100, "end_ms": 2200, "ja": "あっ", "zh": "啊"},  # silent 100ms
            {"id": "u0003", "start_ms": 3000, "end_ms": 5000, "ja": "乙", "zh": "乙"},
        ]
        result = speaker_cluster.cluster_cues_from_samples(total, 0, rows, n_speakers=2)
        self.assertEqual(len(result["assignments"]), 3)
        self.assertTrue(result["assignments"]["u0002"]["low_confidence"])
        self.assertGreaterEqual(result["low_confidence_count"], 1)


if __name__ == "__main__":
    unittest.main()
