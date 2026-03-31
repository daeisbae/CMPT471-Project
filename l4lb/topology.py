from __future__ import annotations

import argparse
import os
import shlex
import signal
import time
from pathlib import Path
from subprocess import Popen
from typing import Any


def _require_mininet() -> tuple[Any, Any, Any, Any, Any]:
    try:
        from mininet.cli import CLI
        from mininet.net import Mininet
        from mininet.nodelib import LinuxBridge
        from mininet.node import OVSKernelSwitch
        from mininet.topo import Topo
    except ImportError as exc:  # pragma: no cover - depends on system package
        raise SystemExit(
            "Mininet is not installed. Install Mininet on a Linux host before running the topology."
        ) from exc
    return CLI, Mininet, LinuxBridge, OVSKernelSwitch, Topo


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


class LoadBalancerTopoBase:
    def build(self) -> None:
        switch = self.addSwitch("sw0")
        self.addHost("c1", ip="10.0.0.11/24")
        self.addHost("c2", ip="10.0.0.12/24")
        self.addHost("lb", ip="10.0.0.10/24")
        self.addHost("s1", ip="10.0.0.21/24")
        self.addHost("s2", ip="10.0.0.22/24")
        self.addHost("s3", ip="10.0.0.23/24")

        for node in ("c1", "c2", "lb", "s1", "s2", "s3"):
            self.addLink(node, switch)


def build_topology_class() -> type:
    _, _, _, _, topo_base = _require_mininet()

    class LoadBalancerTopo(LoadBalancerTopoBase, topo_base):  # type: ignore[misc, valid-type]
        pass

    return LoadBalancerTopo


def resolve_switch_class(switch_type: str) -> Any:
    _, _, linux_bridge, ovs_kernel_switch, _ = _require_mininet()
    if switch_type == "linuxbridge":
        return linux_bridge
    if switch_type == "ovs":
        return ovs_kernel_switch
    raise ValueError(f"Unsupported switch type: {switch_type}")


def popen_in_host(host: Any, command: str) -> Popen[str]:
    return host.popen(["bash", "-lc", command], text=True)


def launch_backend(host: Any, name: str, port: int, response_delay: float, log_dir: Path) -> Popen[str]:
    repo_root = _repo_root()
    log_path = log_dir / f"{name}.jsonl"
    command = (
        f"cd {shlex.quote(str(repo_root))} && "
        "PYTHONUNBUFFERED=1 "
        "python3 -m l4lb.backend_server "
        f"--name {name} --host 0.0.0.0 --port {port} "
        f"--response-delay {response_delay} "
        f"--log-path {shlex.quote(str(log_path))}"
    )
    return popen_in_host(host, command)


def launch_load_balancer(host: Any, policy: str, log_dir: Path) -> Popen[str]:
    repo_root = _repo_root()
    log_path = log_dir / "load_balancer.jsonl"
    backend_flags = " ".join(
        [
            "--backend s1,10.0.0.21,9001",
            "--backend s2,10.0.0.22,9002",
            "--backend s3,10.0.0.23,9003",
        ]
    )
    command = (
        f"cd {shlex.quote(str(repo_root))} && "
        "PYTHONUNBUFFERED=1 "
        "python3 -m l4lb.load_balancer "
        "--listen-host 10.0.0.10 --listen-port 9000 "
        f"--policy {policy} "
        f"{backend_flags} "
        "--connect-timeout 0.5 --stream-timeout 3.0 "
        "--health-interval 0.5 --health-timeout 0.25 "
        f"--log-path {shlex.quote(str(log_path))}"
    )
    return popen_in_host(host, command)


def stop_process(process: Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except Exception:  # pragma: no cover - defensive cleanup
        process.kill()
        process.wait(timeout=5)


def start_interactive_demo(policy: str, s3_delay: float, log_dir: str, switch_type: str) -> None:
    CLI, Mininet, _, _, _ = _require_mininet()
    topology_class = build_topology_class()
    switch_class = resolve_switch_class(switch_type)
    log_path = Path(log_dir).resolve()
    log_path.mkdir(parents=True, exist_ok=True)

    net = Mininet(topo=topology_class(), switch=switch_class, controller=None, autoSetMacs=True)
    processes: list[Popen[str]] = []
    try:
        net.start()
        backends = {
            "s1": launch_backend(net["s1"], "s1", 9001, 0.05, log_path),
            "s2": launch_backend(net["s2"], "s2", 9002, 0.05, log_path),
            "s3": launch_backend(net["s3"], "s3", 9003, s3_delay, log_path),
        }
        processes.extend(backends.values())
        time.sleep(1)
        balancer = launch_load_balancer(net["lb"], policy, log_path)
        processes.append(balancer)
        time.sleep(1)
        print(f"Interactive topology running. Logs: {log_path}")
        CLI(net)
    finally:
        for process in reversed(processes):
            stop_process(process)
        if "net" in locals():
            net.stop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Interactive Mininet topology for the L4 load balancer.")
    parser.add_argument(
        "--policy",
        choices=["round_robin", "least_connections"],
        default="round_robin",
    )
    parser.add_argument(
        "--switch-type",
        choices=["ovs", "linuxbridge"],
        default="ovs",
    )
    parser.add_argument("--s3-delay", type=float, default=0.05)
    parser.add_argument("--log-dir", default=os.path.join("/tmp", "l4lb-demo"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    start_interactive_demo(
        policy=args.policy,
        s3_delay=args.s3_delay,
        log_dir=args.log_dir,
        switch_type=args.switch_type,
    )


if __name__ == "__main__":
    main()
