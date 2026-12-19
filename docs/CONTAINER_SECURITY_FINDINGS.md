# Container security release gate

**Step 1 — Zero remaining container scan findings in the release stack.** Source builds eliminated the earlier critical Jaeger finding and all Prometheus findings. The owner subsequently approved removing Grafana and the affected signed plugins from the release. The prior Grafana image scan had nine raw alerts, including two SDK module-level matches verified non-applicable and seven linked signed-plugin findings (four HIGH, two MEDIUM, one LOW). All eight fresh runtime image scans returned zero findings after their tags were matched to running image IDs. [File-level inventory and verification](PUBLICATION_SECURITY_REVIEW.md) · [Previous image audit](IMAGE_SECURITY_FINDINGS.md)

## Latest publication security checkpoint

| Service | Latest Docker Scout findings |
| --- | ---: |
| Nginx, API, PostgreSQL, Redis and lab images | 0 each |
| Prometheus 3.17.0, source build with Go 1.27.5 and official reduced-discovery build option | 0 |
| Jaeger v2.23.0-flowforge.1, source build with patched Collector and Brotli dependencies | 0 |
| Grafana 13.4.0, patched core and original signed required plugins | Retired from the release configuration with all bundled plugins. Previous raw findings are historical. |

The source-build files and reviewed locks for Prometheus and Jaeger live in `infra/observability`. The former four HIGH Grafana findings were CVE-2026-97044, CVE-2026-97047, CVE-2026-97048 and CVE-2026-97050. Retiring the affected service removes the seven linked findings and both SDK matches from the shipped stack. The vendor plugin binaries themselves remain historically affected. No risk was accepted. The full disposition and historical package locations are in the [Step 1 security report](PUBLICATION_SECURITY_REVIEW.md).

## Caddy findings

The retired Caddy production configuration enabled TLS, response compression, static file serving and reverse proxying, with the administrative API disabled. Reachability assessments below are historical and based on that configuration and the affected routines. No finding was accepted as unreachable. The current production image contains Nginx and no Caddy binary or compiled Go dependencies.

| Advisory (all HIGH) | Affected component in scanned binary | Published fix | Caddy configuration exposure | Disposition |
| --- | --- | --- | --- | --- |
| [CVE-2026-116587](https://github.com/advisories/GHSA-mgcc-cww5-fp2q) | Go dependency: go-jose/v3 3.0.5 | No fixed v3 release identified; v4.1.6 fixes the v4 branch | JWK parsing is implicated. No JOSE authentication or JWK endpoint was configured. TLS issuer and dependency call paths remained unverified. | Eliminated by Nginx replacement. |
| [CVE-2026-116591](https://github.com/advisories/GHSA-fpmh-frq8-7rj8) | Go dependency: klauspost/compress 1.20.1 | 1.20.2 | Response encoder differs from affected decoder; other paths unverified. | Patched source scan, then removed with Caddy. |
| [CVE-2026-78661](https://pkg.go.dev/vuln/GO-2026-6860) | Go dependency: x/net 0.60.0 | 0.62.0 | No configured HTML parsing feature; dependency paths unverified. | Patched source scan, then removed with Caddy. |
| [CVE-2026-97044](https://pkg.go.dev/vuln/GO-2026-7051) | Go dependency and standard library: x/net 0.60.0 and Go 1.27.3 | x/net 0.64.0; Go 1.27.5 | Hostname or HTTP authority processing potentially exposed IDNA routines. | Patched source scan, then removed with Caddy. |
| [CVE-2026-97047](https://pkg.go.dev/vuln/GO-2026-7052) | Go dependency and standard library: x/net 0.60.0 and Go 1.27.3 | x/net 0.64.0; Go 1.27.5 | Reverse proxy response-trailer processing potentially exposed. | Patched source scan, then removed with Caddy. |
| [CVE-2026-97048](https://pkg.go.dev/vuln/GO-2026-7037) | Go standard library 1.27.3 | Go 1.27.5 | HTTP and multipart header handling could intersect request and upload traffic. | Patched source scan, then removed with Caddy. |
| [CVE-2026-97050](https://pkg.go.dev/vuln/GO-2026-7038) | Go standard library 1.27.3 | Go 1.27.5 | Administration API disabled and proxy forwarded JSON; internal JSON paths unverified. | Patched source scan, then removed with Caddy. |

The previous PostgreSQL scan reported 66 inherited-layer findings in the removed `gosu` binary. Gate C confirmed every reported location was `/usr/local/bin/gosu`, the executable was absent, and the running service used UID 70. The Dockerfile now copies the patched official PostgreSQL 17.12 filesystem into a new final stage, eliminating the inherited executable layer. The rebuilt image indexed 62 packages with zero findings. Development and the isolated laboratory use these same database and Redis images. The [prior audit](IMAGE_SECURITY_FINDINGS.md#postgresql-scanner-residuals) preserves the historical advisory IDs.

## Remediation attempts

1. Official image: pulled `caddy:2.11.9-alpine` with digest `sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0`. The repeat production scan reported 18 vulnerabilities, including the same seven HIGH findings. [Official Caddy releases](https://github.com/caddyserver/caddy/releases)
2. Source-build candidate: compiled pinned xcaddy 0.4.7, Caddy 2.11.9, Go 1.27.5, klauspost/compress 1.20.2 and x/net 0.64.0 using a SHA-256-verified official Go archive. The successful build reported `go1.27.5` and image digest `sha256:d0381894e2085d32bcee85d0d66646212e4b8aa66be18e21bbdf0050e39fc616`. Scout reported seven vulnerabilities, comprising one HIGH, four MEDIUM and two unspecified. The sole HIGH finding was `CVE-2026-116587` in go-jose/v3. [Go downloads](https://go.dev/dl/), [xcaddy releases](https://github.com/caddyserver/xcaddy/releases)
3. Nginx comparison: the official `nginx:1.30.9-alpine` image reported 23 vulnerabilities (one CRITICAL, four HIGH). The active edge uses the pinned Alpine 3.25.1 base with current OS updates and Alpine's Nginx 1.30.9-r0, headers-more and envsubst packages. Its final production scan indexed 26 packages and reported zero vulnerable packages. The edge and development console both use this base. The production edge runs as UID 10001, requires an operator-provided certificate chain and key, and has a loopback readiness check. The final image replaces the Caddy dependency entirely.

The command `docker build --target production-caddy-source -t flowforge-caddy-source:verification frontend` exited 1 during the xcaddy installation:

```text
ERROR: error committing xqgv47ohwsfr3j7kv2roedoe5: write /var/lib/docker/buildkit/containerd-overlayfs/metadata_v2.db: read-only file system
```

Windows subsequently reported zero bytes free on the system disk. With owner approval, Docker was stopped and its virtual disk moved to the workspace drive on December 19 after checksum-verifying the original, destination and independent temporary recovery copy. The restart verified all 58 containers, 37 volumes and 57 unique image IDs. The system drive regained 58 GiB free. A damaged Go image layer caused an additional build error; a checksum-verified fresh Go download eliminated it. The temporary recovery copy was removed after inventory and engine validation.

### Final production edge scan

```text
$ docker scout cves --format sarif --output .flowforge-runtime/scout-nginx-production-final.sarif local://ffprodverify-web
Indexed 26 packages
No vulnerable package detected
Report written to .flowforge-runtime/scout-nginx-production-final.sarif
```

The production edge uses externally managed certificates. HTTPS remains enforced, including the exact configured redirect host and port, HSTS, CSP, framing protection, nosniff, referrer policy, server-header removal, WebSocket upgrades, upload limits, and private health endpoints. Authentication, webhook, and API key rate limiting remains in the application and Redis. The local certificate is disposable. Public issuance and renewal require acceptance by the deployment operator.

## Initial whole-stack and observability remediation

Docker Scout 1.28.0 scanned the actual images used in the first clean-stack run. The registry's `latest` manifest digests were separately confirmed to match the three pinned stable versions below. The Grafana and Jaeger application payloads retain their upstream binaries on the updated Alpine 3.25.1 runtime to remove OS-package vulnerabilities. Their final scan still reports compiled dependencies that require a patched vendor build or further source remediation.

| Image | First clean-run findings | Latest official comparison | Remediated findings |
| --- | ---: | ---: | ---: |
| API, scheduler, workers and migrator (one image ID) | 0 | — | 0 |
| Nginx HTTPS edge | 0 | — | 0 |
| Development/lab Nginx console | 0 | — | 0 |
| Lab API | 0 | — | 0 |
| PostgreSQL production and lab | 66 each | — | 0, patched final filesystem |
| Redis production / lab | 0 / 19 | — | 0, shared patched runtime |
| Prometheus 3.5.0 → 3.17.0 | 131 | 11 | 11 (5 HIGH, 4 MEDIUM, 2 LOW) |
| Grafana 12.3.0 → 13.4.0 | 280 | 46 | 14 (6 HIGH, 5 MEDIUM, 2 LOW, 1 unspecified) |
| Jaeger 2.12.0 → 2.23.0 | 183 | 35 | 14 (1 CRITICAL, 6 HIGH, 5 MEDIUM, 1 LOW, 1 unspecified) |

The exact-image rescan after the second clean-stack run confirmed the remediated column. At that checkpoint, the scanner reported 39 advisories across the three observability images, including one CRITICAL and 17 HIGH, counted once per advisory per image. The ignored local evidence directory contains nine `scout-release-*.sarif` baseline files: production API, web, db, redis, prometheus, grafana and traces, plus laboratory API and web. Workers, scheduler and migrator share the production API image. Laboratory PostgreSQL and Redis use the same runtime images as production. Every core and laboratory baseline report contains zero advisories. The subsequent Step 1 results above supersede that observability baseline.

The observability endpoints remain loopback-bound on the host. Their network and resource constraints reduce exposure; internal requests can nevertheless reach their parsers. The explicit Jaeger configuration now accepts OTLP over HTTP with identity or gzip encoding, caps request bodies at 4 MiB, and keeps the unused query gRPC interface on container loopback. This follows the vendor's workaround for the zstd receiver vulnerability and retains memory-backed trace storage and the query UI.

### Historical pre-Step-1 HIGH and CRITICAL findings

Recorded 2026-12-19 before the subsequent source and plugin minimization work. The original observations below are preserved as the remediation baseline. The latest Step 1 table above supersedes their disposition. The component versions are scanner metadata rather than guarantees of an available patched vendor image.

| Image(s) | Advisory | Severity | Affected component / available fix | Exposure assessment |
| --- | --- | --- | --- | --- |
| Jaeger | CVE-2026-111497 | CRITICAL | brotli 1.2.2 → 1.2.7 | Input-dependent decoder allocations. Compression and network restrictions reduce exposure; binary call paths have not been proven unreachable. |
| Jaeger | GHSA-vf52-ppm4-c35w | HIGH | OTel Collector confighttp and configgrpc → 1.71.0 | The vulnerable zstd receiver path is mitigated using HTTP-only ingestion and an explicit compression allowlist. Query gRPC is container-loopback only. Overall reachability has not been verified for every compiled server path. |
| Jaeger | CVE-2026-78661 | HIGH | x/net 0.61.0 → 0.62.0 | HTML parser dependency. Actual Jaeger call paths remain unverified. |
| Prometheus, Grafana, Jaeger | CVE-2026-97044 | HIGH | x/net and Go standard library → x/net 0.64.0 and Go 1.27.5 | Hostname processing can encounter attacker-controlled values in broader deployments. |
| Prometheus, Grafana, Jaeger | CVE-2026-97047 | HIGH | x/net and Go standard library → x/net 0.64.0 and Go 1.27.5 | Reverse-proxy response trailer handling may be reachable from connected backends. |
| Prometheus, Grafana, Jaeger | CVE-2026-97048 | HIGH | Go standard library → 1.27.5 | HTTP parsing and related handling require reachability analysis. |
| Prometheus, Grafana, Jaeger | CVE-2026-97050 | HIGH | Go standard library → 1.27.5 | Compiled JSON decoding routines may handle incoming or retrieved data. |
| Grafana | CVE-2026-21728 | HIGH | bundled Tempo plugin dependency → Tempo 2.8.4 | Resource allocation in Tempo queries. FlowForge provisions Prometheus and Jaeger rather than Tempo; plugin call-path verification remains pending. |
| Grafana | CVE-2026-28377 | HIGH | bundled Tempo plugin dependency → Tempo 2.10.3 | Tempo server configuration exposure involving S3 encryption keys. FlowForge configures local Jaeger memory storage; compiled plugin reachability remains unverified. |
| Prometheus | CVE-2026-42154 | HIGH | scanner reports a dirty pseudo-version; advisory reports fix in Prometheus 3.11.3 / 3.5.3 LTS | The actual upstream image is 3.17.0; this appears to be a version-attribution discrepancy that needs confirmation against the advisory and binary. |

### Other historical pre-Step-1 scanner advisories

The original residual inventory is retained for comparison. Raw SARIF output is retained under the ignored runtime directory. Consult the Step 1 report for the historical Grafana inventory and final retirement disposition.

| Image | Severity | Advisory IDs |
| --- | --- | --- |
| Prometheus | MEDIUM | CVE-2026-44903, CVE-2026-40179, CVE-2020-8911, CVE-2026-97049 |
| Prometheus | LOW | CVE-2020-8912, CVE-2026-97053 |
| Grafana | MEDIUM | CVE-2026-128085, CVE-2026-128086, CVE-2020-8911, CVE-2026-97049, CVE-2026-97054 |
| Grafana | LOW | CVE-2020-8912, CVE-2026-97053 |
| Grafana | Unspecified | GO-2026-5932 |
| Jaeger | MEDIUM | CVE-2026-128085, CVE-2026-97049, CVE-2026-97054, GHSA-cx3c-rmcx-ff35, CVE-2026-97045 |
| Jaeger | LOW | CVE-2026-97053 |
| Jaeger | Unspecified | GO-2026-5932 |

References: [Prometheus releases](https://github.com/prometheus/prometheus/releases), [Grafana releases](https://github.com/grafana/grafana/releases), [Jaeger releases](https://github.com/jaegertracing/jaeger/releases), [Jaeger configuration](https://www.jaegertracing.io/docs/2.23/deployment/configuration/), [Go release history](https://go.dev/doc/devel/release).
