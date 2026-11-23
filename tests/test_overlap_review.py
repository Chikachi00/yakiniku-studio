import unittest

import numpy as np

from overlap_review import overlap_regions


class OverlapReviewTests(unittest.TestCase):
    def test_short_spikes_do_not_create_review_candidates(self):
        scores = np.zeros(80, dtype=np.float32)
        scores[2:14] = 0.90
        scores[20:38] = 0.75
        self.assertEqual(list(overlap_regions(scores, 120000, 2000)), [
            {"start_ms": 120360, "end_ms": 120664, "score": 0.75}
        ])

    def test_results_are_clipped_to_the_requested_excerpt(self):
        scores = np.full(30, 0.80, dtype=np.float32)
        self.assertEqual(list(overlap_regions(scores, 480000, 500)), [
            {"start_ms": 480022, "end_ms": 480500, "score": 0.8}
        ])
