# Project Outcomes Template

## Project title

Adaptive Layer 4 Load Balancer with Health Checks

## Team / presenter

- Name:
- Course:
- Presentation date:

## Objective

State the project goal in 2-3 sentences:

- What was built
- Which scheduling policies were compared
- Which failure conditions were tested

## Environment

- OS and kernel:
- Python version:
- Mininet version:
- Machine or VM details:

## Implementation summary

- Load balancer behavior:
- Health-check method:
- Passive failure detection:
- Recovery method:

## Scenarios

### Normal traffic

- Client load:
- Backend delay settings:
- Key observation:

### Slow backend

- Which backend was slowed:
- Delay used:
- Key observation:

### Backend failure and recovery

- Which backend was stopped:
- Stop time:
- Restart time:
- Key observation:

## Result tables

### Round robin

| Scenario | Avg latency (ms) | P95 latency (ms) | Throughput (req/s) | Fairness | Failover (s) | Recovery (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal |  |  |  |  | N/A | N/A |
| Slowdown |  |  |  |  | N/A | N/A |
| Failure |  |  |  |  |  |  |

### Least connections

| Scenario | Avg latency (ms) | P95 latency (ms) | Throughput (req/s) | Fairness | Failover (s) | Recovery (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal |  |  |  |  | N/A | N/A |
| Slowdown |  |  |  |  | N/A | N/A |
| Failure |  |  |  |  |  |  |

## Evidence to show in class

- Load balancer log excerpt showing backend selection
- Backend logs showing per-server request counts
- Summary table or chart from `report.json`
- One example of failover and one example of recovery

## Peer feedback

- Feedback received during presentation:
- Minor changes made before final submission:

## Final conclusion

Write a short conclusion:

- Which policy performed better under normal load
- Which policy handled slowdown better
- How quickly failover and recovery happened
- Any limitations or next improvements
