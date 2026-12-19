# Publication security review — Step 1

**Status: zero remaining findings in the scanned release stack.** The seven remaining signed datasource advisories were resolved by the owner-approved removal of the affected service and its release artifacts. Prometheus and Jaeger remain supported. The earlier inventories below document historical builds and file locations. Step 2, external publication, commits, tags and cloud deployment require subsequent approval. The original working Git repository has no commits.

## Application and repository findings

| Severity | Repository location | Finding | Remediation |
| --- | --- | --- | --- |
| Medium | `backend/app/core/config.py:58-69` | Production mode did not independently refuse insecure session cookies, HTTP/default development origins, or an enabled lab. These were controlled by the production Compose overlay, leaving a direct-start misconfiguration risk. | Production settings now reject insecure cookies, missing or non-HTTPS origins and an enabled lab. |
| Medium | `backend/app/core/config.py:88-91` | Production password validation rejected known placeholders but permitted short or reused database and Redis passwords. | Require at least 16 characters for each password and reject reuse. Existing generated development and production verification secrets remain local. |
| Medium | `backend/app/main.py:106-115`, `frontend/nginx-production.conf.template:17`, `frontend/nginx.conf:48-53` | The API documentation loaded floating third-party JavaScript and CSS from a CDN on the application origin. | Pin `swagger-ui-dist` 5.36.0 in the frontend lockfile and serve the assets from the console origin. External schema validation is disabled. The docs-specific CSP permits local assets and the inline initialization code. The bundle's third-party license and notices ship with the assets. |
| Low | `backend/app/main.py:74-83` | FastAPI also registered redundant framework-default documentation routes on the direct API. | Disable the default `/docs`, `/redoc`, and `/openapi.json` routes. Keep the documented `/api/docs` and `/api/openapi.json` console endpoints. Debug mode is explicitly disabled. |
| Low | `.gitignore:15,19`, `infra/check_release_files.py:14-30,65` | Rotated logs, a generic logs directory, SQLite rollback journals and credentials contained in connection URLs needed explicit publication protections. | Expand ignore rules and the candidate scanner, including exact comparison against ignored connection URLs and extracted URL passwords. |
| Informational | `.env.example:1-2`, `.env.production.example` | Development and production templates are required for setup. | Secret fields remain empty placeholders. Generated deployment secrets stay in ignored local files. |

Production management routes require workspace privileges and deployment-operator authorization where applicable. The lab requires a specific deployment and operator grant. Browser mutations require an explicit request marker and an exact allowed origin when provided. API keys have explicit scopes. Pydantic request validation, workspace route authorization, network allowlists, and the existing session/CSRF regression suite remain active. The HTTPS console returns 404 for `/metrics`, `/labz`, `/readyz`, and `/healthz`. Both documented API reference routes and the same-origin Swagger bundle return 200.

## Original container advisory inventory

The original final Docker Scout reports recorded 39 image-level advisories across the observability stack. The table below lists each distinct advisory and the affected images. The repository line identifies the vendor dependency declaration. The scanner identified affected compiled binaries and does not provide a source-code line within those third-party executables.

- **P** — `compose.observability.yaml:12`, Prometheus 3.17.0, `/bin/prometheus` and `/bin/promtool`.
- **G** — `infra/observability/Dockerfile.grafana:1`, Grafana 13.4.0, `/usr/share/grafana/bin/grafana` and affected bundled datasource executables under `/usr/share/grafana/data/plugins-bundled/`.
- **J** — `infra/observability/Dockerfile.jaeger:1`, Jaeger 2.23.0, `/cmd/jaeger/jaeger-linux`.

| Severity | Advisory | Original location | Description | Initial remediation evidence |
| --- | --- | --- | --- | --- |
| Critical | CVE-2026-111497 | J | Crafted Brotli data causes excessive decoder memory allocations. | Patched dependency version 1.2.7 available. Source-build remediation under verification. |
| High | GHSA-vf52-ppm4-c35w | J | OTLP zstd decoding can allocate a large history buffer from a small request. | HTTP-only ingestion, compression allowlist and request limits mitigate exposure. Patched Collector build under verification. |
| High | CVE-2026-78661 | J | HTML parser text-node processing has quadratic memory and copy costs. | Patched x/net 0.62.0 or newer required. |
| High | CVE-2026-97044 | P, G, J | Oversized Unicode hostname labels cause excessive IDNA conversion work. | Go 1.27.5 and x/net 0.64.0 or newer required. |
| High | CVE-2026-97047 | P, G, J | A malicious backend can exhaust proxy processing with response trailers. | Go 1.27.5 and x/net 0.64.0 or newer required. |
| High | CVE-2026-97048 | P, G, J | Crafted MIME continuation parameters can amplify memory allocations. | Go 1.27.5 required. |
| High | CVE-2026-97050 | P, G, J | Certain malformed JSON payloads can cause disproportionate decoding errors and resource use. | Go 1.27.5 required. |
| High | CVE-2026-21728 | G, bundled Tempo plugin | Oversized Tempo query limits can exhaust memory. | Tempo 2.8.4 fixes the vulnerable dependency. The unused plugin's removal is under verification. |
| High | CVE-2026-28377 | G, bundled Tempo plugin | A Tempo configuration endpoint can reveal an S3 encryption key. | Tempo 2.10.3 fixes the affected dependency. The unused plugin's removal is under verification. |
| High | CVE-2026-42154 | P | Remote read accepts an oversized declared decompressed length. | **Verified fixed in installed release.** The vendor's patch commit is an ancestor of the binary's exact revision. Scout's pseudo-version attribution still reports it. |
| Medium | CVE-2026-44903 | P | Histogram bucket labels can inject script into the legacy heatmap UI. | **Verified fixed in installed release.** The exact upstream fix is an ancestor of the installed binary revision. |
| Medium | CVE-2026-40179 | P | Crafted metric names and labels can inject script into tooltip and metric-explorer UI rendering. | **Verified fixed in installed release.** The exact upstream fix is an ancestor of the installed binary revision. |
| Medium | CVE-2020-8911 | P, G | The AWS Go SDK v1 S3 encryption client has a padding-oracle weakness with particular attacker access. | No fixed v1 release. Migration to v2 or elimination from the binary requires vendor-level work. |
| Medium | CVE-2026-128085 | G, J | OpenTelemetry attribute-length limiting can be bypassed with specially formed Unicode values. | Patched OpenTelemetry 1.47.0 or newer required. |
| Medium | CVE-2026-128086 | G | OpenTelemetry baggage parsing can amplify memory consumption. | Patched OpenTelemetry 1.47.0 or newer required. |
| Medium | CVE-2026-97045 | J | HTML text-node namespace handling can produce an unsafe result after re-parsing. | Patched x/net 0.62.0 or newer required. |
| Medium | CVE-2026-97049 | P, G, J | Multipart field metadata can retain an oversized header in memory. | Go 1.27.5 required. |
| Medium | CVE-2026-97054 | G, J | Concurrent response-header and oversized-body handling can cause a server panic. | Go 1.27.4 or newer required. |
| Medium | GHSA-cx3c-rmcx-ff35 | J | Exporter batching metadata can collide across tenants under particular queue configurations. | Patched exporterhelper 0.164.0 or newer required. |
| Low | CVE-2020-8912 | P, G | The AWS Go SDK v1 S3 encryption client permits algorithm substitution under particular storage access. | No fixed v1 release. SDK v2 migration or dependency removal required. |
| Low | CVE-2026-97053 | P, G, J | An HTTPS proxy can receive subsequent request contents because of incorrect connection pooling under particular proxy use. | Go 1.27.5 required. |
| Unspecified | GO-2026-5932 | G, J | Deprecated OpenPGP implementation in x/crypto has unresolved design weaknesses. | Updated x/crypto or replacement of the affected dependency required. |

The three Prometheus version-attribution findings were checked through the official release metadata, advisory records and GitHub ancestry API. The installed official image prints version 3.17.0 and revision `09044a3c117f`. The fixes `04055ee19081`, `38f23b9075ce` and `07c6232d159b` respectively are all direct ancestors (`behind_by=0`). The official patched release v3.11.3 is also an ancestor. The full source revision is pinned in the Prometheus Dockerfile and the raw scanner counts are preserved for transparency. [Remote-read fix](https://github.com/prometheus/prometheus/pull/18584) · [Histogram UI fix](https://github.com/prometheus/prometheus/commit/38f23b9075ce) · [Tooltip UI fix](https://github.com/prometheus/prometheus/commit/07c6232d159b)

The independently maintained Alpine packages were also built and scanned. Alpine Prometheus 3.13.5 reported 16 findings and eight HIGH. Alpine Grafana 12.4.14 reported 22 findings and ten HIGH. Neither is an improvement on the current vendor images. No alternative was substituted solely to lower the version number.

## Previous container security checkpoint

Prometheus and Jaeger were rebuilt from their exact upstream source revisions with the verified Go 1.27.5 toolchain, checked-in Go dependency locks and SHA-256-verified official UI archives. The initial Go image had damaged files from the disk-full incident, so the compiler was downloaded afresh from the official Go distribution and checksum-verified. Both reproducible images were then independently rescanned. The Prometheus source build initially retained two AWS SDK v1 advisories. Source dependency analysis identified the unused Outscale discovery module as the importing path. The final build uses the upstream `remove_all_sd` tag, retains static, file and HTTP discovery, and explicitly fails if either executable still imports AWS SDK v1. This meets FlowForge's static scrape configuration without retaining the unused cloud discovery providers.

Grafana retains its original signed Prometheus and Jaeger data sources and canvas panel. Removing unused bundled data sources eliminated five raw advisories, including the two Tempo HIGH findings. Automatic plugin installation, plugin updates and the plugin administration UI are disabled. Its active external plugin directory is new and empty, preventing old downloaded plugins from being loaded from the existing verification volume. Both provisioned dashboards still show their original 17 and 9 panels, and Prometheus source health returns HTTP 200. The official plugin catalog confirmed that Jaeger 13.0.9 and Prometheus 13.3.2 are the latest signed versions available, matching the installed plugins. No unsigned replacement plugin was enabled.

| Actual scanned image | Prior advisories | Current advisories |
| --- | ---: | ---: |
| Production API, workers, scheduler and migrator | 0 | 0 |
| Production web, PostgreSQL and Redis | 0 each | 0 each |
| Lab API and web | 0 each | 0 each |
| Prometheus 3.17.0, source rebuild | 11 | **0** (202 packages indexed) |
| Jaeger v2.23.0-flowforge.1, source rebuild | 14 | **0** (353 packages indexed) |
| Reduced Grafana 13.4.0 | 14 | **9** (576 packages indexed) |
| Observability aggregate | 39 | **9**, comprising 4 HIGH, 3 MEDIUM and 2 LOW |

All remaining advisories are in the same pinned Grafana vendor payload at `infra/observability/Dockerfile.grafana:1` and `:32`. In the following inventory, **Core** means `/usr/share/grafana/bin/grafana`, **Prometheus plugin** means the signed executable in `data/plugins-bundled/prometheus/`, and **Jaeger plugin** means the signed executable in `data/plugins-bundled/jaeger/`. No source line is supplied by the scanner for compiled third-party executables.

| Severity | Advisory | Affected file | Description and remaining remediation |
| --- | --- | --- | --- |
| HIGH | CVE-2026-97044 | Core and both plugins | Hostname IDNA processing can cause excessive CPU work. A supported rebuild with Go 1.27.5 and patched x/net is required. |
| HIGH | CVE-2026-97047 | Core and both plugins | Malicious backend response trailers can amplify proxy work. A supported rebuild with Go 1.27.5 and patched x/net is required. |
| HIGH | CVE-2026-97048 | Core and both plugins | Crafted MIME header continuation parameters can amplify allocations. A supported rebuild with Go 1.27.5 is required. |
| HIGH | CVE-2026-97050 | Core and both plugins | Malformed JSON may cause disproportionate decoding work. A supported rebuild with Go 1.27.5 is required. |
| MEDIUM | CVE-2020-8911 | Core | The AWS SDK v1 S3 encryption client has a padding-oracle weakness. A vendor migration to SDK v2 or proof of dependency removal is required. |
| MEDIUM | CVE-2026-97049 | Core and both plugins | Multipart headers can retain excessive memory. A supported rebuild with Go 1.27.5 is required. |
| MEDIUM | CVE-2026-97054 | Both plugins | Concurrent oversized-body and header handling may panic. A supported rebuild with Go 1.27.4 or newer is required. |
| LOW | CVE-2020-8912 | Core | The AWS SDK v1 S3 encryption client has an algorithm-negotiation weakness. SDK v2 migration or dependency removal is required. |
| LOW | CVE-2026-97053 | Core and both plugins | Incorrect HTTPS proxy connection-pool reuse may reveal request contents in specific configurations. A supported rebuild with Go 1.27.5 is required. |

The official Grafana release remains 13.4.0. Its required signed datasource versions remain the most recent catalog releases. Recompiling those binaries independently would invalidate the vendor signatures, while enabling unsigned plugin loading would weaken the trust boundary. The remaining nine findings are open with no acceptance or suppression. Review by 2026-12-26 and before public release. [Grafana releases](https://github.com/grafana/grafana/releases) · [Prometheus datasource catalog](https://grafana.com/grafana/plugins/prometheus/) · [Jaeger datasource catalog](https://grafana.com/grafana/plugins/jaeger/)

## Historical follow-on Grafana remediation checkpoint

The Grafana OSS 13.4.0 server was rebuilt from upstream revision `4382f47d9e67` using Go 1.27.5 and the reviewed Go workspace locks, including x/net 0.65.0 and x/crypto 0.62.0. The full revision is pinned in the Grafana Dockerfile. The candidate used the original vendor frontend and signed datasource payload. Its isolated smoke test returned healthy database status, both dashboards with 17 and 9 panels, HTTP 200 for the Prometheus datasource, and confirmed both original signed plugin manifests are present. The final repository-locked build reproduced the independently scanned patched core binary byte-for-byte. Both retained signed plugin binaries and their manifests also matched the official vendor image SHA-256 hashes. Docker Scout no longer reports the six Go advisories against the rebuilt core. The two signed datasource binaries retain seven Go advisories, including four HIGH.

The official Govulncheck 1.11.0 binary scanner independently found linked vulnerable functions for all seven plugin advisories in both datasource executables. Its scan of the rebuilt server reported only the two AWS S3 encryption advisories as module-level matches, without any affected-package or vulnerable-function finding. Both official Go vulnerability records identify the `github.com/aws/aws-sdk-go/service/s3/s3crypto` package. An exact `go list -deps` analysis of the patched server contains 43 SDK v1 packages and zero S3 crypto packages. The repository build now refuses to compile if the affected S3 crypto package enters the executable. These two CVEs are verified non-applicable to the compiled server. They remain visible in the raw Docker Scout package-level report and have not been suppressed or accepted as risks. [GO-2022-0635](https://pkg.go.dev/vuln/GO-2022-0635) · [GO-2022-0646](https://pkg.go.dev/vuln/GO-2022-0646)

| ID | Severity | Repository file and line | Description | Disposition and proposed remaining fix |
| --- | --- | --- | --- | --- |
| CVE-2026-97044 | HIGH | `infra/observability/Dockerfile.grafana:30,62` | Excessive CPU from Unicode hostname processing. | Core fixed. Both signed plugins still contain affected functions. A vendor-signed rebuild using Go 1.27.5 and x/net 0.64.0 or newer is required. |
| CVE-2026-97047 | HIGH | `infra/observability/Dockerfile.grafana:30,62` | Backend response trailers can amplify proxy work. | Core fixed. Both signed plugins remain affected. Obtain a vendor-signed rebuild using patched Go and x/net. |
| CVE-2026-97048 | HIGH | `infra/observability/Dockerfile.grafana:30,62` | Crafting MIME header continuations increases memory consumption. | Core fixed. Both signed plugins remain affected. Obtain vendor-signed Go 1.27.5 or newer builds. |
| CVE-2026-97050 | HIGH | `infra/observability/Dockerfile.grafana:30,62` | Malformed JSON can cause disproportionate resource use. | Core fixed. Both signed plugins remain affected. Obtain vendor-signed Go 1.27.5 or newer builds. |
| CVE-2020-8911 | MEDIUM | `infra/observability/grafana-lock/go.mod:364`, `Dockerfile.grafana:24-25` | AWS SDK v1 S3 encryption padding-oracle issue. | Verified non-applicable to the compiled core: affected package absent at build time and in the binary scan. The SDK module remains used for other functionality. No risk accepted. |
| CVE-2026-97049 | MEDIUM | `infra/observability/Dockerfile.grafana:30,62` | Oversized multipart headers can retain excessive memory. | Core fixed. Both signed plugins remain affected. Obtain vendor-signed Go 1.27.5 or newer builds. |
| CVE-2026-97054 | MEDIUM | `infra/observability/Dockerfile.grafana:30,62` | Concurrent HTTP oversized-body and header handling can panic. | Plugin-only finding. Obtain vendor-signed Go 1.27.4 or newer builds. |
| CVE-2020-8912 | LOW | `infra/observability/grafana-lock/go.mod:364`, `Dockerfile.grafana:24-25` | AWS SDK v1 S3 encryption algorithm substitution. | Verified non-applicable to the compiled core: affected package absent at build time and in the binary scan. No risk accepted. |
| CVE-2026-97053 | LOW | `infra/observability/Dockerfile.grafana:30,62` | HTTPS proxy connection-pool reuse can expose a request in some configurations. | Core fixed. Both signed plugins remain affected. Obtain vendor-signed Go 1.27.5 or newer builds. |

The refreshed official catalogs still return Grafana 13.4.0, Prometheus datasource 13.3.2 and Jaeger datasource 13.0.9. These releases offer no newer signed plugin payload. The final running Grafana API reported `valid` Grafana vendor signatures for both data sources, with an empty active external plugin directory, unsigned-plugin loading disabled, and automatic installation disabled. Replacing signed plugins with unsigned independently compiled artifacts would weaken verification. Seven linked advisories remain open (four HIGH, two MEDIUM, one LOW), with no risk acceptance. The original scanner retains nine raw alerts. Review again by 2026-12-26.

The patched Grafana server is still upstream Grafana OSS. Its source revision and build recipe are pinned and its upstream license and notices remain in the vendor payload. The repository's MIT license covers the original FlowForge code. Distribution of modified Grafana binaries requires separate compliance with the upstream license. [Upstream Grafana license](https://github.com/grafana/grafana/blob/v13.4.0/LICENSE)

## Secrets, samples, and history

- Gitleaks 8.30.1 was acquired from its official release and the archive SHA-256 was verified. The initial working-directory scan (`gitleaks dir . --redact=100 --max-target-megabytes 20`) found 699 matches in ignored local material, including 14 in local environment files, 652 in the ignored runtime directory and 33 in the virtual environment. Zero matches were in Git-eligible files. The scan skips files larger than 20 MB, including generated scanner caches and binaries. The report's secret fields were confirmed redacted without printing any values.
- The repeat working-directory scan found 703 matches, all ignored: 656 in local runtime/tooling artifacts, 33 in installed virtual-environment packages and 14 in local environment files. The independent scan of all 277 Git-eligible files returned zero findings and exit status 0. No candidate exceeded the 20 MB full-directory scan limit. The final full-directory report again had no unredacted secret fields. Operational environment secrets and the local verification certificate remain private; temporary drill state and backups are held for the later publication-hygiene checkpoint.
- `gitleaks git . --redact=100 --log-opts=--all` completed with zero findings and zero commits. `git rev-list --all --count` returned 0. No historical private data exists in Git because there is no Git history yet.
- The six screenshots were visually inspected. They depict generated demo accounts, synthetic workflow data, and disposable worker identifiers. No actual account email, token, password, private file path, or credential value was visible. Example workflow data is synthetic.
- `.env`, `.env.lab`, `.env.release-check`, `.env.production-verification`, generated documentation assets, database journals, uploads, dependency trees, logs and test artifacts are excluded by Git rules. The operational local environments contain real generated credentials and should remain private.

### Follow-on verification of all 703 historical matches

| Local category | Rule type and count | Classification |
| --- | --- | --- |
| `.flowforge-runtime/scout-cache` | 419 Sourcegraph token, 28 generic key | 418 SHA-1 SBOM checksums, one layer diff ID, 14 other layer/package digests and 14 base64-encoded OCI configuration records. |
| `.flowforge-runtime/audit-tools` | 200 generic key | License-expression package license index and identifiers. |
| `.venv` | 25 generic key, eight private key | Installed library definitions, type hints, generated descriptors, tests and eight Gevent TLS test-fixture keys. |
| Ignored source-build logs | Two Sourcegraph token, two generic key | Known pinned source commit IDs and Go module integrity checksums. |
| Gitleaks bundled README | One generic key, one Sidekiq secret | Scanner documentation examples. |
| `.env`, `.env.lab`, `.env.release-check`, `.env.production-verification` | 14 generic key | Generated local operational credentials. Keep private. |
| `.flowforge-runtime/restore-drill.json` | Two generic key | Synthetic isolated restore-test credentials. Keep private. |
| `.flowforge-runtime/production-tls` | One private key | Local test certificate private key. Keep private. |
| **Total** | **421 Sourcegraph token, 272 generic key, 9 private key, 1 Sidekiq secret = 703** | 686 metadata/example/fixture matches and 17 expected private local credential-bearing matches. |

The source and match reports were compared in memory without displaying secrets. All 703 matches are outside publication candidates. All 14 base64 OCI configuration records were additionally decoded and checked, with zero nonempty secret-like environment assignments or exact local credential matches. Nineteen distinct generated credential values were checked against flagged artifacts, all Git-eligible source files and the retained logs of 32 FlowForge containers. No unexpected artifact, candidate or container log contained an exact local credential match. No Git commits or public repository exist, and no actual secret exposure was found. Credential rotation was therefore unnecessary for the examined values. The operational environment files, the local TLS private key, and restore-test state remain deliberately excluded from the clean export.

The ignore and publication checks now explicitly cover common virtual environment directory names, dependency directories, coverage, caches, logs, uploads, local databases and test artifacts. Both environment templates contain blank secret fields and safe example settings. The first indexed-file scan flagged five public source commit hashes in this report's prose as apparent Sourcegraph tokens; those public commit references were abbreviated in the publication documentation without using a scanner suppression rule. Exact pins remain in the Dockerfiles. A new isolated local Git repository is exported only from the source's Git-eligible files, with its index scanned using the exact indexed blobs. Its commit history remains empty until the explicit commit approval.

## Verification

| Check | Result |
| --- | --- |
| Python dependency audits | Runtime 74 and development 82 entries checked, zero known vulnerabilities. |
| Npm dependency audits | Both all-dependency and production-only scans returned zero findings after adding Swagger UI. |
| Local backend | 81 passed, 22 environment-specific skips. |
| PostgreSQL/Redis integration | 92 passed, 11 documented opt-in skips. |
| Frontend | TypeScript, lint, Vitest (2 tests) and production build passed. Generated third-party UI assets were excluded from source linting and Tailwind class scanning. |
| Production browser | 15 passed, one dedicated-lab test skipped. The new real-browser Swagger test verified the same-origin page, schema and bundled assets. |
| Dedicated lab browser | The first attempt selected the system Python interpreter, which lacked `httpx2`. The unchanged test passed with the project virtual environment in 39.2s. |
| Production container startup | Rebuilt API and frontend with all ten services healthy. Public internal health, telemetry and lab endpoints returned 404. |
| Live HTTPS and telemetry | The first run received a transient HTTP 404 while the collector had no matching batched trace. The verification helper now treats that response as pending and retains its eventual linked-trace assertion. The next run passed secure cookie flags, CSRF rejections, protected internal routes, actual worker execution, Prometheus scraping, both Grafana dashboards, and a linked API-to-worker Jaeger trace. No tested synthetic credential appeared in the five queried service logs. Temporary full sampling was restored to the normal configuration and API/workers were healthy. |
| Build and scan | Repository-locked Prometheus and Jaeger source images built, started and scanned with zero findings. The reduced Grafana image started with an empty active external plugin directory and both intact provisioned data sources. Grafana still has the nine advisories listed above. |

### Historical follow-on verification results, before Grafana retirement

| Check | Latest result |
| --- | --- |
| Repository-locked Grafana core | Build and final Docker Scout scan succeeded. The new core binary exactly matched the independently scanned candidate. Both required original vendor-signed plugin binaries and their manifests matched the official image. |
| Live monitoring and security | Final isolated HTTPS smoke passed secure sessions, CSRF rejection, protected routes, a worker execution, Prometheus scraping, both Grafana dashboards, linked Jaeger traces and no tested credential in five service logs. Grafana reported both required plugin signatures as valid. |
| Go binary vulnerability scan | Patched core contains only two AWS SDK module-level records, no implicated S3 crypto package and no linked vulnerable function for either advisory. Seven advisories are confirmed in each retained signed datasource executable. |
| Python and npm audits | Repeated Python runtime and development audits returned zero across 74 and 82 entries. Full and runtime npm audits returned zero findings. |
| Publication file and ignore checks | The refreshed source checker examined 280 publication candidate files with zero hits. Environment template secret fields remain blank. The source working Git repository has no tracked files or commits. |
| Release gate | Seven applicable findings remain open; zero risks accepted. Step 2, external repository publication and cloud deployment remain pending. |

Private operator-generated credentials and scan evidence stay in ignored local files. The separate clean repository is a local review artifact. No remote repository or cloud service has been created.

## Final remediation of the seven remaining findings

The owner approved removal of Grafana with Prometheus, Jaeger and core FlowForge functionality retained. The active Compose overlay, Grafana-specific Dockerfile, dependency locks, dashboard provisioning, setup password generation and verification dependencies were removed. The isolated release project removed its retired Grafana container and retained existing data volumes. The remaining services use Prometheus' query and alerts interface, Jaeger's native trace interface and the workspace-scoped FlowForge dashboards. The previous file locations are recorded for traceability because the Grafana build files have since been removed.

| Advisory | Severity | Former repository location | Description | Final disposition |
| --- | --- | --- | --- | --- |
| CVE-2026-97044 | HIGH | `infra/observability/Dockerfile.grafana:30,62` | Unicode hostname processing CPU amplification | Resolved by removal of affected signed plugins. |
| CVE-2026-97047 | HIGH | Same former Dockerfile | Backend response trailer processing amplification | Resolved by removal of affected signed plugins. |
| CVE-2026-97048 | HIGH | Same former Dockerfile | MIME header continuation memory amplification | Resolved by removal of affected signed plugins. |
| CVE-2026-97050 | HIGH | Same former Dockerfile | Malformed JSON decoding resource consumption | Resolved by removal of affected signed plugins. |
| CVE-2026-97049 | MEDIUM | Same former Dockerfile | Multipart header memory retention | Resolved by removal of affected signed plugins. |
| CVE-2026-97054 | MEDIUM | Same former Dockerfile | Concurrent oversized HTTP request handling panic | Resolved by removal of affected signed plugins. |
| CVE-2026-97053 | LOW | Same former Dockerfile | Incorrect HTTPS proxy connection reuse | Resolved by removal of affected signed plugins. |

The two historical AWS S3 crypto module matches, CVE-2020-8911 and CVE-2020-8912, were verified non-applicable to the former linked core. Removing Grafana removes those package-level alerts also. The vendor plugin files were retired, and no advisory was waived or accepted as a risk.

The refreshed npm audits found zero vulnerabilities across all and runtime dependencies. The refreshed Python audits found zero vulnerabilities across 74 runtime and 82 development entries. A replay of the classification of all 703 original Gitleaks matches found zero Git-eligible matches, zero unexpected exact local-credential matches in the flagged artifacts, zero matches in eligible publication files, and zero matches in 31 retained FlowForge container logs. The original 17 confidential local artifact matches remain protected by ignore rules; the other 686 historical matches were scanner metadata, public examples or installed test fixtures.

The new redacted full-directory Gitleaks scan counted 806 matches, including 759 in the ignored runtime directory, 33 in the virtual environment and 14 in ignored environment files. The 103 additional matches were 92 public references in vulnerability scan evidence, 10 public revision hashes in superseded private exports and one previous redacted report metadata entry. None matched a generated credential. Zero matches were in Git-eligible source files and no report secret field was unredacted. The source publication checker returned zero hits across 272 eligible files.

The isolated HTTPS smoke verified secure cookie attributes, CSRF rejection, protected internal routes, real worker execution, collection of the database-backed Prometheus metrics, the six alert rules, both monitoring interfaces, and a linked API-to-worker Jaeger trace. No test credential was found in five service logs. The normal trace sampling configuration was restored afterward.

Docker Scout 1.28.0 completed fresh scans of the eight runtime image references used by the production and laboratory projects, after matching each tag to the running container image ID. Every report contains zero advisories. Both projects' workers, schedulers and migrators share their respective scanned API images, and the laboratory database and Redis share the scanned production images. An initial scan was interrupted because a test rebuild changed the local database tag. Only the isolated verification and lab database and Redis containers were recreated with their persistent volumes, and the exact-image scan then completed. All nine production services and seven lab services returned healthy. The retired Grafana containers were removed from the verification and development projects, with the former volumes retained.

| Fresh check | Result |
| --- | --- |
| Local backend pytest | 81 passed, 22 skipped for environment or opt-in dependencies. |
| PostgreSQL/Redis pytest | 92 passed, 11 skipped. The first cached test image produced 47 Alembic configuration errors, 45 passes and 11 skips. Rebuilding the test target without cache resolved the missing configuration and the full integration suite passed. |
| Static checks, UI build and components | Ruff lint and format, TypeScript, ESLint, Vite production build and 2 component tests passed. |
| Production browser | 15 passed, one dedicated-lab test skipped. |
| Dedicated lab browser | The first launch inherited an HTTPS-only flag from the production browser command and was rejected by the test configuration. Clearing that flag allowed the unchanged test to pass, 1 passed in 42.0 seconds. |
| Exact-image scans | 0 critical, 0 high, 0 medium, 0 low and 0 other advisories across all eight scanned runtime image references. |
| Risk acceptance | 0. |

The separate clean export is initialized locally with only eligible files staged, the example environment templates and tested ignore rules retained, and no commits, tags or remotes. The export process requires zero Gitleaks findings in the indexed file mirror and full Git history before marking the copy current. Step 2 remains subject to the owner's approval.
