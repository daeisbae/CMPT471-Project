from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from statistics import mean
from typing import Any, Iterable


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    file_path = Path(path)
    if not file_path.exists():
        return records
    with file_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def percentile(values: Iterable[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def jains_fairness(counts: Iterable[int]) -> float:
    values = [count for count in counts if count >= 0]
    total = sum(values)
    if not values or total == 0:
        return 0.0
    squared_total = total * total
    denominator = len(values) * sum(count * count for count in values)
    return squared_total / denominator if denominator else 0.0


def summarize_client_results(
    records: Iterable[dict[str, Any]],
    expected_backends: Iterable[str] | None = None,
) -> dict[str, Any]:
    rows = list(records)
    successes = [row for row in rows if row.get("success")]
    failures = [row for row in rows if not row.get("success")]
    latencies = [float(row["latency_ms"]) for row in successes]
    backends = Counter(row["backend"] for row in successes if row.get("backend"))
    if expected_backends is not None:
        for backend in expected_backends:
            backends.setdefault(backend, 0)
    duration_s = max((float(row["finished_at"]) for row in rows), default=0.0) - min(
        (float(row["started_at"]) for row in rows),
        default=0.0,
    )
    throughput_rps = (len(successes) / duration_s) if duration_s > 0 else 0.0
    return {
        "requests": len(rows),
        "successes": len(successes),
        "failures": len(failures),
        "success_rate": (len(successes) / len(rows)) if rows else 0.0,
        "avg_latency_ms": mean(latencies) if latencies else 0.0,
        "p95_latency_ms": percentile(latencies, 0.95),
        "throughput_rps": throughput_rps,
        "connections_per_backend": dict(backends),
        "fairness": jains_fairness(backends.values()),
    }


def summarize_transition_delays(
    events: Iterable[dict[str, Any]],
    controls: Iterable[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    event_rows = sorted(events, key=lambda row: row["ts"])
    control_rows = sorted(controls, key=lambda row: row["ts"])
    summary: dict[str, dict[str, float]] = {}

    for control in control_rows:
        backend = control["backend"]
        action = control["action"]
        matching_event = _find_matching_event(event_rows, backend, action, control["ts"])
        if not matching_event:
            continue
        label = "failover_s" if action == "stop" else "recovery_s"
        summary.setdefault(backend, {})[label] = matching_event["ts"] - control["ts"]

    return summary


def _find_matching_event(
    events: list[dict[str, Any]],
    backend: str,
    action: str,
    control_ts: float,
) -> dict[str, Any] | None:
    wanted = "backend_unhealthy" if action == "stop" else "backend_recovered"
    for event in events:
        if event.get("event") != wanted:
            continue
        if event.get("backend") != backend:
            continue
        if event["ts"] >= control_ts:
            return event
    return None
