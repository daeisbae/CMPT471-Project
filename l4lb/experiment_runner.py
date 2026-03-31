from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import Popen
from typing import Any

from .metrics import load_jsonl, summarize_client_results, summarize_transition_delays
from .topology import (
    build_topology_class,
    launch_backend,
    launch_load_balancer,
    popen_in_host,
    resolve_switch_class,
    stop_process,
    _require_mininet,
)


@dataclass
class Scenario:
    name: str
    backend_delays: dict[str, float]
    controls: list[dict[str, Any]] = field(default_factory=list)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _default_scenarios() -> dict[str, Scenario]:
    return {
        "normal": Scenario(
            name="normal",
            backend_delays={"s1": 0.05, "s2": 0.05, "s3": 0.05},
        ),
        "slowdown": Scenario(
            name="slowdown",
            backend_delays={"s1": 0.05, "s2": 0.05, "s3": 1.2},
        ),
        "failure": Scenario(
            name="failure",
            backend_delays={"s1": 0.05, "s2": 0.05, "s3": 0.05},
            controls=[
                {"offset_s": 2.0, "action": "stop", "backend": "s2"},
                {"offset_s": 6.0, "action": "start", "backend": "s2"},
            ],
        ),
    }


def _launch_client(
    host: Any,
    client_id: str,
    requests: int,
    concurrency: int,
    output_path: Path,
) -> Popen[str]:
    repo_root = _repo_root()
    command = (
        f"cd {shlex.quote(str(repo_root))} && "
        "PYTHONUNBUFFERED=1 "
        "python3 -m l4lb.client "
        "--host 10.0.0.10 --port 9000 "
        f"--client-id {client_id} "
        f"--requests {requests} --concurrency {concurrency} "
        f"--output-path {shlex.quote(str(output_path))}"
    )
    return popen_in_host(host, command)


def _apply_control(
    net: Any,
    backend_processes: dict[str, Popen[str]],
    control: dict[str, Any],
    log_dir: Path,
) -> tuple[dict[str, Any], Popen[str] | None]:
    backend = control["backend"]
    action = control["action"]
    timestamp = time.time()
    launched_process: Popen[str] | None = None
    if action == "stop":
        stop_process(backend_processes.get(backend))
    elif action == "start":
        host = net[backend]
        port = {"s1": 9001, "s2": 9002, "s3": 9003}[backend]
        response_delay = 0.05
        launched_process = launch_backend(host, backend, port, response_delay, log_dir)
        backend_processes[backend] = launched_process
    else:
        raise ValueError(f"Unsupported control action: {action}")
    return {"backend": backend, "action": action, "ts": timestamp}, launched_process


def run_scenario(
    policy: str,
    scenario: Scenario,
    requests_per_client: int,
    concurrency: int,
    output_dir: Path,
    switch_type: str,
) -> dict[str, Any]:
    _, Mininet, _, _, _ = _require_mininet()
    topology_class = build_topology_class()
    switch_class = resolve_switch_class(switch_type)
    scenario_dir = output_dir / f"{policy}_{scenario.name}"
    shutil.rmtree(scenario_dir, ignore_errors=True)
    scenario_dir.mkdir(parents=True, exist_ok=True)

    net = Mininet(topo=topology_class(), switch=switch_class, controller=None, autoSetMacs=True)
    processes: list[Popen[str]] = []
    backend_processes: dict[str, Popen[str]] = {}
    controls: list[dict[str, Any]] = []

    try:
        net.start()
        backend_ports = {"s1": 9001, "s2": 9002, "s3": 9003}
        for backend, delay in scenario.backend_delays.items():
            process = launch_backend(net[backend], backend, backend_ports[backend], delay, scenario_dir)
            backend_processes[backend] = process
            processes.append(process)

        time.sleep(1)
        balancer = launch_load_balancer(net["lb"], policy, scenario_dir)
        processes.append(balancer)
        # Give the user-space load balancer enough time to bind before clients start.
        time.sleep(2)

        client_outputs = {
            "c1": scenario_dir / "c1_results.jsonl",
            "c2": scenario_dir / "c2_results.jsonl",
        }
        client_processes = [
            _launch_client(net["c1"], "c1", requests_per_client, concurrency, client_outputs["c1"]),
            _launch_client(net["c2"], "c2", requests_per_client, concurrency, client_outputs["c2"]),
        ]
        processes.extend(client_processes)

        pending_controls = sorted(scenario.controls, key=lambda item: item["offset_s"])
        started_at = time.time()

        while True:
            elapsed = time.time() - started_at
            while pending_controls and elapsed >= pending_controls[0]["offset_s"]:
                control = pending_controls.pop(0)
                control_record, launched_process = _apply_control(net, backend_processes, control, scenario_dir)
                controls.append(control_record)
                if launched_process is not None:
                    processes.append(launched_process)
            if all(process.poll() is not None for process in client_processes) and not pending_controls:
                break
            time.sleep(0.2)

        time.sleep(2)

        all_client_rows = []
        for output in client_outputs.values():
            all_client_rows.extend(load_jsonl(output))
        lb_events = load_jsonl(scenario_dir / "load_balancer.jsonl")
        summary = summarize_client_results(all_client_rows, expected_backends=("s1", "s2", "s3"))
        summary["transition_delays"] = summarize_transition_delays(lb_events, controls)
        summary["policy"] = policy
        summary["scenario"] = scenario.name
        summary["controls"] = controls

        summary_path = scenario_dir / "summary.json"
        with summary_path.open("w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2, sort_keys=True)
            handle.write("\n")
        return summary
    finally:
        for process in reversed(processes):
            stop_process(process)
        net.stop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Mininet experiments for the adaptive L4 load balancer.")
    parser.add_argument(
        "--policy",
        choices=["round_robin", "least_connections", "both"],
        default="both",
    )
    parser.add_argument(
        "--scenario",
        choices=["normal", "slowdown", "failure", "all"],
        default="all",
    )
    parser.add_argument(
        "--switch-type",
        choices=["ovs", "linuxbridge"],
        default="ovs",
    )
    parser.add_argument("--requests-per-client", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--output-dir", default=os.path.join("/tmp", "l4lb-results"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scenarios = _default_scenarios()
    scenario_names = list(scenarios) if args.scenario == "all" else [args.scenario]
    policies = ["round_robin", "least_connections"] if args.policy == "both" else [args.policy]
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    all_summaries = []
    for policy in policies:
        for scenario_name in scenario_names:
            summary = run_scenario(
                policy=policy,
                scenario=scenarios[scenario_name],
                requests_per_client=args.requests_per_client,
                concurrency=args.concurrency,
                output_dir=output_dir,
                switch_type=args.switch_type,
            )
            all_summaries.append(summary)

    report_path = output_dir / "report.json"
    with report_path.open("w", encoding="utf-8") as handle:
        json.dump(all_summaries, handle, indent=2, sort_keys=True)
        handle.write("\n")


if __name__ == "__main__":
    main()
