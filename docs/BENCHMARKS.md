# Benchmarks

The v1.0 release candidate repeated the 100-task scaling comparison. The Phase 8 lab supplied the backlog, failure, recovery, and Locust results. Each observation applies to the recorded workload and environment.

The raw Docker resource samples retain CPU, memory, network and block I/O, and process counts. The published files omit container identifiers.

## Release candidate scaling comparison

Each trial used the same 100-task parallel workflow workload with two Celery processes per worker. The Docker Desktop Linux VM had 16 logical CPUs and 7.4 GiB RAM. Throughput divides successful tasks by submission-to-settlement time. Queue wait starts when the durable outbox row is written and ends at worker claim. The report includes p50, p95, and p99 measurements. Docker snapshots captured CPU and memory without personal credentials or data.

| Workers | Successful tasks/s | Workflow p95 | Queue wait p95 | Scaling efficiency |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 8.54 | 11.16 s | 9.74 s | 100% |
| 2 | 15.13 | 6.21 s | 4.60 s | 89% |
| 4 | 22.86 | 4.26 s | 2.65 s | 67% |

All three trials completed 100 tasks with zero failures. [Candidate chart, report, and raw data](../benchmarks/results/release-candidate/REPORT.md)

## Phase 8 scaling baseline

| Workers | Successful tasks/s | Workflow p95 | Queue wait p95 | Scaling efficiency |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 7.86 | 12.32 s | 10.52 s | 100% |
| 2 | 15.54 | 6.23 s | 4.86 s | 99% |
| 4 | 17.91 | 5.19 s | 3.49 s | 57% |

![Measured throughput and queue latency by worker count](../benchmarks/results/local-scaling/comparison.png)

## Backlogs, failures, and API latency

- The four-worker lab finished 1,000 tasks at 22.24 successful tasks/s. The first run timed out while other suites ran and was cancelled.
- The four-worker lab finished all 10,000 tasks over 500 workflows in 361.83 seconds, at 27.64 successful tasks/s. Queue-wait p95 was 93.02 seconds. This workload used shorter tasks than the 100-task scaling comparison.
- After a worker was terminated, the first successful retry took 16.46 seconds. After the scheduler restart, the last workflow finished 24.20 seconds after the restart was requested. Both scenarios finished all 100 tasks.
- The sequential retry-exhaustion trial ended with 95 successes and five expected failures.
- Locust recorded 603 requests and zero failures over 20 seconds with eight users of the lab’s health endpoints. Approximate p50, p95, and p99 were 11, 26, and 52 ms.

The throughput comparison uses one observation per worker count and is specific to the synthetic workload. The host runner saves JSON and CSV with timings, topology, environment and sampling metadata. [Reports, charts and raw measurements](../benchmarks/results/README.md) · [Reproduction commands](OBSERVABILITY.md#reproduce-benchmarks)

## Production HTTPS edge smoke load (2026-12-18)

The isolated production Compose stack was healthy with two workers, concurrency two, and a local Caddy CA. Locust 2.48.0 used the opt-in `ProductionEdgeTraffic` workload against the certificate-validated loopback edge, with five users, ramp-up of two users/s, and a 30-second run. These observations measure the registration-status and static console-document HTTP endpoints, including the five initial registration-state probes. They do not measure workflow throughput or public-network latency.

| Requests | Failed | Requests/s | p50 | p95 | p99 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 573 | 0 (0%) | 19.63 | 5 ms | 10 ms | 19 ms |

The 381 steady-state registration-status requests had p95 10 ms and the 187 console-document requests had p95 5 ms. The five initial TLS probes had p95 approximately 2,076 ms. The local CSV is retained under the ignored `.flowforge-runtime` directory.
