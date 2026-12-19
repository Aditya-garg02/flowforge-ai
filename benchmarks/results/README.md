# Local benchmark results

These are single-run observations from the isolated FlowForge lab on Docker Desktop. The Linux VM reported 16 logical CPUs and 7.4 GiB of memory. Worker containers used two Celery processes each. The individual reports include their exact topology, task delay, fault, and time boundaries.

The v1.0 candidate 100-task trials measured 8.54, 15.13, and 22.86 successful tasks/s with one, two, and four workers. Each finished all 100 tasks. [Candidate report, chart, and raw samples](release-candidate/REPORT.md)

## Phase 8 baseline

| Workers | Successful tasks/s | Workflow p95 | Queue wait p95 | Scaling efficiency |
| --- | ---: | ---: | ---: | ---: |
| 1 | 7.86 | 12.32 s | 10.52 s | 100% |
| 2 | 15.54 | 6.23 s | 4.86 s | 99% |
| 4 | 17.91 | 5.19 s | 3.49 s | 57% |

Each scaling trial completed the same 100-task parallel workload successfully. [Scaling report, chart, and raw samples](local-scaling/REPORT.md)

- The worker-termination trial finished all 100 tasks. The first successful retry followed the kill by 16.46 seconds. [Worker recovery](local-worker-recovery/REPORT.md)
- The scheduler-restart trial finished all 100 tasks. The final workflow completed 24.20 seconds after the restart request. [Scheduler recovery](local-scheduler-recovery/REPORT.md)
- The sequential retry-exhaustion trial produced 95 successful tasks and five expected failures. [Sequential trial](local-sequential-retries/REPORT.md)
- The four-worker, 1,000-task backlog trial completed all tasks at 22.24 successful tasks per second. Queue-wait p95 was 29.11 seconds. The first attempt timed out while other suites were running and was cancelled. [Backlog rerun](local-backlog/REPORT.md)
- The four-worker, 10,000-task backlog trial completed 500 workflows with zero task failures in 361.83 seconds, at 27.64 successful tasks per second. Workflow p95 was 182.76 seconds and queue-wait p95 was 93.02 seconds. [10,000-task trial](local-10000/REPORT.md)
- Locust used eight concurrent clients for 20 seconds against the same lab API. It recorded 603 requests including designation checks, with zero failures and aggregate p50, p95, and p99 of 11 ms, 26 ms, and 52 ms. [Locust CSV](locust-local_stats.csv)

The raw JSON records Docker's CPU and memory samples. Short trials produce few samples and can miss peaks. The comparison uses one workload shape and one trial per worker count. [Methodology and reproduction](../../docs/OBSERVABILITY.md)
