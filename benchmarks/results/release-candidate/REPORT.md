# FlowForge lab benchmark

One trial per configuration. Each trial uses freshly created synthetic workflows with equivalent input, topology and task delays. Throughput divides successful tasks by experiment submission-to-settlement time. Queue wait measures dispatch creation to worker claim. Percentiles use linear interpolation of observed durations. Worker CPU and memory are sampled using Docker stats at approximately three-second intervals. Worker recovery measures time to first successful retry. Scheduler recovery measures time to final workflow completion after the requested restart.

Host Windows-11-10.0.26300-SP0

Docker VM 16 logical CPUs, 7.4 GiB RAM

| Workers | Successful tasks/s | Duration (s) | Workflow p95 (s) | Queue wait p95 (s) | Recovery (s) | Efficiency |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 8.537 | 11.714 | 11.159 | 9.737 | — | 1.000 |
| 2 | 15.131 | 6.609 | 6.211 | 4.596 | — | 0.886 |
| 4 | 22.862 | 4.374 | 4.262 | 2.646 | — | 0.670 |

![Throughput and observed queue wait](comparison.png)

[Raw observations](results.json) · [CSV summary](summary.csv)
