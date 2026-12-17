"""Check the source-time rules shared by training and the live evaluator."""

import unittest

from evaluation.time_series.metrics import (
    classify_window, confusion_metrics, episode_intervals, match_alerts, summarize_events,
)


class SharedMetricTests(unittest.TestCase):
    def test_overlap_uses_half_open_intervals(self):
        episodes = episode_intervals([(5, 0), (10, 1), (12, 1), (20, 0), (30, 1)])
        self.assertEqual(episodes, [[10, 20], [30, 31]])
        self.assertFalse(classify_window(0, 10, episodes))
        self.assertTrue(classify_window(0, 11, episodes))
        self.assertFalse(classify_window(20, 30, episodes))

    def test_confusion_counts_and_missing_denominators(self):
        empty = confusion_metrics([])
        self.assertIsNone(empty["accuracy"])
        self.assertEqual(confusion_metrics([(True, False)])["precision"], 0)
        results = confusion_metrics([(False, False), (False, True), (True, False), (True, True)])
        self.assertEqual([results[key] for key in ("tn", "fp", "fn", "tp")], [1, 1, 1, 1])
        self.assertEqual(results["accuracy"], 0.5)
        self.assertEqual(results["f1"], 0.5)

    def test_alert_boundaries_duplicates_and_source_hours(self):
        row = match_alerts("run", [(10, 20), (30, 40)], [9, 10, 19, 20], 3600)
        metrics = summarize_events([row])
        self.assertEqual(metrics["episodes"], 2)
        self.assertEqual(metrics["detected"], 1)
        self.assertEqual(metrics["duplicate_alerts"], 1)
        self.assertEqual(metrics["false_alerts_per_recorded_hour"], 2)
        self.assertEqual(metrics["median_detection_delay_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
