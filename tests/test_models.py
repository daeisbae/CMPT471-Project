from __future__ import annotations

import unittest

from l4lb.metrics import jains_fairness, summarize_client_results, summarize_transition_delays
from l4lb.models import Backend, BackendPool


class BackendPoolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backends = [
            Backend(name="s1", host="10.0.0.21", port=9001),
            Backend(name="s2", host="10.0.0.22", port=9002),
            Backend(name="s3", host="10.0.0.23", port=9003),
        ]

    def test_round_robin_skips_unhealthy_backend(self) -> None:
        pool = BackendPool(self.backends)
        pool.mark_unhealthy("s2", "unit-test")

        selections = [pool.acquire("round_robin").name for _ in range(4)]  # type: ignore[union-attr]

        self.assertEqual(selections, ["s1", "s3", "s1", "s3"])

    def test_least_connections_prefers_lower_active_counts(self) -> None:
        pool = BackendPool(self.backends)

        first = pool.acquire("least_connections")
        second = pool.acquire("least_connections")
        third = pool.acquire("least_connections")

        self.assertEqual([first.name, second.name, third.name], ["s1", "s2", "s3"])

        pool.release("s2")
        fourth = pool.acquire("least_connections")
        self.assertEqual(fourth.name, "s2")

    def test_no_healthy_backend_returns_none(self) -> None:
        pool = BackendPool(self.backends)
        for backend in ("s1", "s2", "s3"):
            pool.mark_unhealthy(backend, "down")

        self.assertIsNone(pool.acquire("round_robin"))


class MetricsTests(unittest.TestCase):
    def test_jains_fairness_includes_zeroes(self) -> None:
        fairness = jains_fairness([10, 10, 0])
        self.assertAlmostEqual(fairness, 0.6666666666666666)

    def test_summarize_client_results_keeps_zero_count_backends(self) -> None:
        rows = [
            {
                "started_at": 1.0,
                "finished_at": 2.0,
                "latency_ms": 100.0,
                "success": True,
                "backend": "s1",
            },
            {
                "started_at": 1.5,
                "finished_at": 2.5,
                "latency_ms": 120.0,
                "success": True,
                "backend": "s2",
            },
        ]

        summary = summarize_client_results(rows, expected_backends=("s1", "s2", "s3"))

        self.assertEqual(summary["connections_per_backend"]["s3"], 0)
        self.assertAlmostEqual(summary["fairness"], 0.6666666666666666)

    def test_transition_summary_matches_control_events(self) -> None:
        events = [
            {"ts": 11.2, "event": "backend_unhealthy", "backend": "s2"},
            {"ts": 16.7, "event": "backend_recovered", "backend": "s2"},
        ]
        controls = [
            {"ts": 10.0, "action": "stop", "backend": "s2"},
            {"ts": 15.0, "action": "start", "backend": "s2"},
        ]

        summary = summarize_transition_delays(events, controls)

        self.assertAlmostEqual(summary["s2"]["failover_s"], 1.2)
        self.assertAlmostEqual(summary["s2"]["recovery_s"], 1.7)


if __name__ == "__main__":
    unittest.main()

