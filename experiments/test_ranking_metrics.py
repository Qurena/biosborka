"""Run with the separate ML Python: -m unittest experiments.test_ranking_metrics."""

import unittest

import numpy as np
from sklearn.metrics import ndcg_score

from experiments.retrieval import metrics


class RankingMetricsTest(unittest.TestCase):
    def setUp(self):
        self.corpus = [{"url": f"https://example.test/{i}"} for i in range(5)]

    def test_graded_dcg_matches_sklearn_with_explicit_exponential_gains(self):
        order = np.array([[1, 3, 0, 2, 4]])
        prediction = np.empty((1, 5))
        prediction[0, order[0]] = [5, 4, 3, 2, 1]
        expected = ndcg_score([[3, 1, 0, 0, 0]], prediction, k=5)
        result = metrics(order, [{"id": "profile", "relevant": {"0": 2, "1": 1}}], self.corpus)
        self.assertAlmostEqual(result["mean"]["ndcg@5"], expected, places=12)

    def test_no_positive_profile_has_undefined_ndcg_and_is_not_called_a_ranking_failure(self):
        result = metrics(
            np.array([[0, 1, 2, 3, 4], [0, 1, 2, 3, 4]]),
            [{"id": "answerable", "relevant": {"0": 1}}, {"id": "none", "relevant": {}}],
            self.corpus,
        )
        self.assertEqual(result["mean"]["ndcg@5"], 1)
        self.assertIsNone(result["queries"][1]["ndcg@5"])
        self.assertEqual(result["profiles_without_positive_judgments"], ["none"])


if __name__ == "__main__":
    unittest.main()
