#set page(margin: 1in)

= Adaptive Layer 4 Load Balancer with Health Checks

== 1. System functionality and design

This project implements a Python Layer 4 TCP load balancer for a Mininet network. Clients connect to one virtual IP, and the balancer forwards each TCP flow to one of three backend servers.

The design has four main parts:

- policy selection with `round_robin` or `least_connections`
- a proxy loop that relays bytes between client and backend
- active health checks that probe each backend on a timer
- passive failure detection that removes a backend after connection or stream errors

The evaluation compares three operating conditions:

- normal traffic
- one slow backend
- backend failure and recovery

The measured outputs are latency, throughput, fairness of connection distribution, failover time, and recovery time.

== 2. Implementation details and limitations

The implementation is in the `l4lb` package.

- #link("l4lb/load_balancer.py")[l4lb/load_balancer.py] accepts client connections, selects a healthy backend, and proxies traffic in both directions.
- #link("l4lb/backend_server.py")[l4lb/backend_server.py] runs simple TCP services with configurable delay so each scenario can be reproduced.
- #link("l4lb/topology.py")[l4lb/topology.py] creates the Mininet topology with two clients, one load balancer, and three servers.
- #link("l4lb/experiment_runner.py")[l4lb/experiment_runner.py] runs the scenarios and records the measurements.

Policy behavior:

- `round_robin` rotates across healthy backends and keeps distribution nearly even.
- `least_connections` sends new flows to the healthy backend with the fewest active connections.

Health behavior:

- Active checks probe each backend on a timer.
- Passive checks mark a backend unhealthy after connection failures or broken proxied streams.
- Recovered servers rejoin the pool automatically.

Limits of the current implementation:

- The measurements come from Mininet inside Docker Desktop on macOS.
- `LinuxBridge` was used for the reported runs because it worked reliably in this container setup.
- The workload is short and synthetic, so it gives a useful comparison but not a full production-style stress test.

== 3. Experimental setup

Topology:

#figure(
  image("topology.svg", width: 100%),
  caption: [Mininet topology used for the experiments.],
)

The reported measurements were collected in the `mininet-standalone` container with `LinuxBridge`. That keeps the topology stable on Docker Desktop, but it also means the numbers should be read as results for this lab setup rather than a native Linux OVS datapath.

Traffic generation:

- 2 clients
- 30 requests per client
- total requests per run: 60
- concurrency per client: 6

Scenario settings:

- Normal: `s1`, `s2`, and `s3` all respond with a `0.05 s` delay
- Slowdown: `s3` responds with a `1.2 s` delay while `s1` and `s2` stay at `0.05 s`
- Failure: `s2` stops at about `2 s` and restarts at about `6 s`

Raw outputs are in #link("report_results/report.json")[report_results/report.json].

== 4. Measurement results and explanation

#align(center)[
  #table(
    columns: 9,
    align: (col, row) => (auto, auto, right, right, right, right, auto, right, right).at(col),
    inset: 6pt,
    stroke: 0.4pt,
    [Policy], [Scenario], [Avg latency (ms)], [P95 latency (ms)],
    [Throughput (req/s)], [Fairness], [Distribution], [Failover (s)],
    [Recovery (s)],
    [Round robin], [Normal], [93.18], [130.48], [119.55], [1.0000], [s1=20, s2=20, s3=20], [N/A], [N/A],
    [Round robin], [Slowdown], [469.97], [1262.72], [15.79], [1.0000], [s1=20, s2=20, s3=20], [N/A], [N/A],
    [Round robin], [Failure], [83.08], [130.60], [135.96], [1.0000], [s1=20, s2=20, s3=20], [0.266], [0.507],
    [Least connections], [Normal], [101.55], [182.00], [110.43], [0.9983], [s1=20, s2=21, s3=19], [N/A], [N/A],
    [Least connections], [Slowdown], [195.59], [1249.60], [44.20], [0.7989], [s1=29, s2=25, s3=6], [N/A], [N/A],
    [Least connections], [Failure], [86.10], [105.48], [134.36], [0.9983], [s1=21, s2=20, s3=19], [0.373], [0.506],
  )
]

=== Normal traffic

Both policies behaved similarly when all three backends had the same delay. Round robin was slightly better in this run, with `93.18 ms` average latency and `119.55 req/s` throughput versus `101.55 ms` and `110.43 req/s` for least connections. The small gap matches the design: when servers are identical, either policy should work well.

=== Slow backend

This case shows the largest policy difference. Round robin still sent `20/60` connections to the slow server, so average latency rose to `469.97 ms` and throughput fell to `15.79 req/s`. Least connections shifted traffic away from `s3`, sent only `6/60` connections there, cut average latency to `195.59 ms`, and raised throughput to `44.20 req/s`. The lower fairness score is expected because the goal in this case is not equal distribution; it is avoiding the overloaded backend.

=== Failure and recovery

Both policies handled backend shutdown and restart without request failures in this workload. Round robin recorded the faster failover time at `0.266 s`, while least connections measured `0.373 s`. Recovery time was almost the same for both policies at about `0.51 s`. This shows that the health-check logic removed failed backends quickly and returned recovered backends without manual changes.

Across the three cases, the main conclusion is clear: `round_robin` is fine when servers behave the same way, `least_connections` is the better policy when one server slows down, and both policies recover quickly after backend failure in this setup.
