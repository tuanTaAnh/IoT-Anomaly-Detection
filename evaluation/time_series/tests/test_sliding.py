"""Check source-time sliding boundaries and incident lifecycle."""

import unittest
import training  # Adds the shared processor modules to the training import path.
from windowing import IncidentConfirmation, SENSORS, SlidingWindowFeatures
from window_routing import window_role


class SlidingTests(unittest.TestCase):
    def test_sliding_uses_30_seconds_without_future_values(self):
        processor = SlidingWindowFeatures()
        closed = []
        for seconds in range(141):
            values = dict.fromkeys(SENSORS, seconds)
            closed.extend(processor.add(seconds, values, seconds))
        self.assertEqual([(row[0], row[1], last) for row, last in closed],
                         [(120, 120, 119), (130, 130, 129), (140, 140, 139)])
        self.assertAlmostEqual(closed[0][0][3][0], 104.5)

    def test_gap_does_not_fabricate_windows(self):
        processor = SlidingWindowFeatures()
        closed = [item for second in [*range(121), *range(370, 402)]
                  for item in processor.add(second, dict.fromkeys(SENSORS, second))]
        self.assertEqual([window[0] for window, _ in closed], [120, 130, 390, 400])

    def test_incident_survives_short_recovery_and_requires_three_normals(self):
        state = IncidentConfirmation()
        decisions = []
        for end, abnormal in enumerate([1, 1, 1, 0, 1, 1, 1, 0, 0, 0, 1, 1, 1], 12):
            action = state.update(end * 10, bool(abnormal))
            if action:
                decisions.append(action)
                state.incident_id = "ticket" if action == "opened" else None
        self.assertEqual(decisions, ["opened", "resolved", "opened"])

    def test_window_routing_is_stable_and_approximately_70_30(self):
        roles = [window_role(516, .7, "PUMP-01", "SKAB-S01", t) for t in range(120, 50120, 10)]
        self.assertEqual(roles, [window_role(516, .7, "PUMP-01", "SKAB-S01", t)
                                 for t in range(120, 50120, 10)])
        self.assertAlmostEqual(roles.count("champion") / len(roles), .7, delta=.025)
