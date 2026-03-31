# Adaptive Layer 4 Load Balancer

This repository implements the project described in [`project_definition.pdf`](/Users/daehyung/Desktop/Programming/test/project_definition.pdf): a Python Layer 4 TCP load balancer for Mininet with round robin and least-connections scheduling, active health checks, passive failure detection, automated experiments, and result summaries.

## Files

- [`l4lb/load_balancer.py`](/Users/daehyung/Desktop/Programming/test/l4lb/load_balancer.py) runs the TCP proxy and health checker.
- [`l4lb/backend_server.py`](/Users/daehyung/Desktop/Programming/test/l4lb/backend_server.py) runs backend TCP services with configurable delay.
- [`l4lb/client.py`](/Users/daehyung/Desktop/Programming/test/l4lb/client.py) generates client traffic and records per-request latency.
- [`l4lb/topology.py`](/Users/daehyung/Desktop/Programming/test/l4lb/topology.py) starts the Mininet topology for an interactive demo.
- [`l4lb/experiment_runner.py`](/Users/daehyung/Desktop/Programming/test/l4lb/experiment_runner.py) runs the normal, slowdown, and failure scenarios and writes summaries.
- [`tests/test_models.py`](/Users/daehyung/Desktop/Programming/test/tests/test_models.py) and [`tests/test_runtime.py`](/Users/daehyung/Desktop/Programming/test/tests/test_runtime.py) validate scheduling, metrics, failover, and recovery behavior without Mininet.
- [`project_outcomes_template.md`](/Users/daehyung/Desktop/Programming/test/project_outcomes_template.md) is a fill-in template for the presentation and final submission.

## Topology

The Mininet layout matches the brief:

```mermaid
graph TD
    sw0((sw0))
    c1[c1<br/>10.0.0.11]
    c2[c2<br/>10.0.0.12]
    lb[lb<br/>10.0.0.10:9000]
    s1[s1<br/>10.0.0.21:9001]
    s2[s2<br/>10.0.0.22:9002]
    s3[s3<br/>10.0.0.23:9003]

    c1 --- sw0
    c2 --- sw0
    lb --- sw0
    s1 --- sw0
    s2 --- sw0
    s3 --- sw0
```

- `c1` at `10.0.0.11`
- `c2` at `10.0.0.12`
- `lb` at `10.0.0.10:9000`
- `s1` at `10.0.0.21:9001`
- `s2` at `10.0.0.22:9002`
- `s3` at `10.0.0.23:9003`

All nodes attach to one switch. Clients connect to the VIP on the load balancer host.

## Scheduling and health

- `round_robin` rotates across healthy backends.
- `least_connections` picks the healthy backend with the fewest active TCP flows.
- Active health checks run on a timer and remove backends that stop accepting TCP connections.
- Passive detection marks a backend unhealthy on connect failures, backend read failures, backend write failures, or backend stream timeouts.
- Recovered backends re-enter the pool automatically when the active probe succeeds again.

## Running the tests

```bash
python3 -m unittest discover -s tests -v
```

## Running the Mininet demo

Mininet is not bundled in this workspace. Run these commands on a Linux machine with Mininet installed.

Interactive demo:

```bash
sudo python3 -m l4lb.topology --policy round_robin --log-dir /tmp/l4lb-demo
```

Interactive demo with a slow `s3`:

```bash
sudo python3 -m l4lb.topology --policy least_connections --s3-delay 1.2 --log-dir /tmp/l4lb-demo
```

Automated experiments:

```bash
sudo python3 -m l4lb.experiment_runner --policy both --scenario all --output-dir /tmp/l4lb-results
```

To run on Docker Desktop for macOS with the bundled Mininet container in [`mininet-docker`](/Users/daehyung/Desktop/Programming/test/mininet-docker), use `LinuxBridge` instead of Open vSwitch:

Interactive demo in the container:

```bash
docker run --rm -it --privileged \
  -v /Users/daehyung/Desktop/Programming/test:/app/projects/test \
  -w /app/projects/test \
  mininet-standalone \
  python3 -m l4lb.topology --policy round_robin --switch-type linuxbridge --log-dir /tmp/l4lb-demo
```

Automated experiment in the container:

```bash
docker run --rm --privileged \
  -v /Users/daehyung/Desktop/Programming/test:/app/projects/test \
  -w /app/projects/test \
  mininet-standalone \
  python3 -m l4lb.experiment_runner \
    --policy round_robin \
    --scenario normal \
    --requests-per-client 6 \
    --concurrency 2 \
    --switch-type linuxbridge \
    --output-dir /app/projects/test/docker_results
```

The runner writes:

- per-request client logs as JSONL
- load balancer and backend event logs as JSONL
- one `summary.json` per scenario/policy
- one aggregated `report.json`

## Metrics

The experiment summaries include:

- average latency
- p95 latency
- throughput in requests per second
- connection counts per backend
- Jain's fairness index over backend connection counts
- failover and recovery delay, when the scenario includes a backend stop/start event

## Notes

- The runtime uses only the Python standard library.
- The Mininet pieces are imported lazily so the local tests can run even when Mininet is missing.
- Health probes consume the same backend TCP ports as data traffic, which keeps the design close to Layer 4 behavior.
- On Docker Desktop for macOS, the project runs successfully with `--switch-type linuxbridge`. The default OVS kernel path is Linux-specific.
