# Container image security findings (2026-12-18)

See the [subsequent release gate assessment](CONTAINER_SECURITY_FINDINGS.md) for the seven edge advisories, published fixes, exposure assessment and current remediation status.

Docker Scout v1.28.0 analyzed the local production images before and after remediation. These are image findings, separate from the dependency-lock audits. The full SARIF evidence remains in the ignored `.flowforge-runtime` directory. Findings below are grouped by severity and disposition, with every reported advisory ID listed. An advisory may appear for multiple images.

| Production image | Initial findings | Final reported findings | Disposition |
| --- | ---: | ---: | --- |
| Python API, scheduler, workers and migrator | 137 | 0 | Fixed by changing the pinned runtime base, applying available OS updates, and removing unused installer tooling from the runtime. |
| Caddy HTTPS edge | 50 | 18 | Open; seven high, seven medium, one low, three unspecified. |
| PostgreSQL | 66 | 66 | Accepted as residual lower-layer detections for this local assessment; all reported locations point to `gosu`, which is absent from the running non-root production container. |
| Redis | 19 | 0 | Fixed by applying available Alpine updates. |

## Fixed findings

The API and Redis final scans reported zero vulnerabilities. The Caddy final image uses the same official Caddy binary on patched Alpine 3.25.1; findings no longer reported after that change are marked fixed in the scanned image. The intermediate API scan reported three installer SBOM findings; removal of the runtime installer eliminated them in the final scan. This section records scanner-observed remediation, without claiming that an advisory's underlying software has been patched in upstream releases.

| Image | Severity | Status | Advisory IDs |
| --- | --- | --- | --- |
| API | CRITICAL | Fixed | `CVE-2026-151129`, `CVE-2026-151128` |
| API | HIGH | Fixed | `CVE-2026-146837`, `CVE-2026-53613`, `CVE-2026-84243`, `CVE-2026-146838`, `CVE-2026-107496`, `CVE-2026-112314`, `CVE-2026-112320`, `CVE-2026-112321`, `CVE-2026-112322`, `CVE-2026-112323`, `CVE-2026-119079`, `CVE-2026-148636`, `CVE-2026-84786`, `CVE-2026-107493`, `CVE-2025-6020`, `CVE-2026-136270`, `CVE-2026-53615`, `CVE-2026-111423`, `CVE-2026-144713`, `CVE-2026-76844`, `CVE-2026-85091`, `CVE-2026-119373`, `CVE-2026-119379`, `CVE-2026-119586`, `CVE-2026-154739`, `CVE-2026-154740`, `CVE-2026-137717`, `CVE-2026-144714`, `CVE-2026-150246` |
| API | MEDIUM | Fixed | `CVE-2025-45582`, `CVE-2026-107884`, `CVE-2026-8643`, `CVE-2026-3219`, `CVE-2026-118380`, `CVE-2026-27456`, `CVE-2026-104357`, `CVE-2026-115819`, `CVE-2026-145576`, `CVE-2026-154741`, `CVE-2026-154742`, `CVE-2026-112315`, `CVE-2026-112317`, `CVE-2026-131917`, `CVE-2026-131918`, `CVE-2026-138338`, `CVE-2026-6357`, `CVE-2026-71199`, `CVE-2026-85977`, `CVE-2026-95690`, `CVE-2024-22365`, `CVE-2026-139841`, `CVE-2026-139843`, `CVE-2026-139845`, `CVE-2026-13346`, `CVE-2025-8869`, `CVE-2026-121481`, `CVE-2026-121757`, `CVE-2026-121758`, `CVE-2026-124024`, `CVE-2026-139842`, `CVE-2026-144716`, `CVE-2026-71200`, `CVE-2026-86805`, `CVE-2026-112316`, `CVE-2026-112318`, `CVE-2026-112319`, `CVE-2026-120666`, `CVE-2026-85231`, `CVE-2026-107364`, `CVE-2026-119371`, `CVE-2026-119372`, `CVE-2026-119375`, `CVE-2026-119376`, `CVE-2026-119378`, `CVE-2026-119591`, `CVE-2026-13595` |
| API | LOW | Fixed | `CVE-2005-2541`, `CVE-2007-5686`, `CVE-2010-0928`, `CVE-2010-4756`, `CVE-2011-3374`, `CVE-2011-3389`, `CVE-2011-4116`, `CVE-2013-4392`, `CVE-2017-18018`, `CVE-2018-20796`, `CVE-2018-5709`, `CVE-2018-6829`, `CVE-2019-1010022`, `CVE-2019-1010023`, `CVE-2019-1010024`, `CVE-2019-1010025`, `CVE-2019-9192`, `CVE-2021-45346`, `CVE-2022-0563`, `CVE-2022-27943`, `CVE-2022-3219`, `CVE-2023-31437`, `CVE-2023-31438`, `CVE-2023-31439`, `CVE-2023-31486`, `CVE-2024-2236`, `CVE-2024-26458`, `CVE-2024-26461`, `CVE-2025-14104`, `CVE-2025-27587`, `CVE-2025-29088`, `CVE-2025-52099`, `CVE-2025-5278`, `CVE-2025-70873`, `CVE-2026-102473`, `CVE-2026-102474`, `CVE-2026-11850`, `CVE-2026-137898`, `CVE-2026-53910`, `CVE-2026-56391`, `CVE-2026-56392`, `CVE-2026-67693`, `CVE-2026-88647`, `CVE-2026-88648`, `CVE-2026-95184`, `CVE-2026-95209`, `CVE-2026-95210`, `CVE-2026-145577`, `CVE-2026-1703`, `CVE-2026-27171`, `CVE-2026-148716`, `CVE-2026-95818`, `CVE-2026-100290`, `CVE-2026-124851`, `CVE-2026-126765`, `CVE-2026-145112`, `CVE-2026-97399` |
| API | UNSPECIFIED | Fixed | `CVE-2026-141999`, `CVE-2026-152923` |
| Caddy | CRITICAL | Fixed | `CVE-2026-4738` |
| Caddy | HIGH | Fixed | `CVE-2026-107494`, `CVE-2026-107496`, `CVE-2026-121482`, `CVE-2026-124709`, `CVE-2026-124747`, `CVE-2026-84786`, `CVE-2026-88823`, `CVE-2026-95692`, `CVE-2026-107493`, `CVE-2026-107891`, `CVE-2026-95691`, `CVE-2026-140044` |
| Caddy | MEDIUM | Fixed | `CVE-2025-60876`, `CVE-2026-120666`, `CVE-2026-84785`, `CVE-2026-88822` |
| Caddy | UNSPECIFIED | Fixed | `CVE-2026-111480`, `CVE-2026-111481`, `CVE-2026-111484`, `CVE-2026-111878`, `CVE-2026-111950`, `CVE-2026-111951`, `CVE-2026-111952`, `CVE-2026-111954`, `CVE-2026-124333`, `CVE-2026-124334`, `CVE-2026-125700`, `CVE-2026-125701`, `CVE-2026-38753`, `CVE-2026-38754`, `CVE-2026-38755` |
| Redis | CRITICAL | Fixed | `CVE-2026-4738` |
| Redis | HIGH | Fixed | `CVE-2026-107494`, `CVE-2026-107496`, `CVE-2026-121482`, `CVE-2026-124709`, `CVE-2026-124747`, `CVE-2026-84786`, `CVE-2026-88823`, `CVE-2026-95692`, `CVE-2026-107493`, `CVE-2026-95691`, `CVE-2026-140044` |
| Redis | MEDIUM | Fixed | `CVE-2025-60876`, `CVE-2026-120666`, `CVE-2026-84785`, `CVE-2026-88822` |
| Redis | UNSPECIFIED | Fixed | `CVE-2026-38753`, `CVE-2026-38754`, `CVE-2026-38755` |
| API (intermediate installer SBOM) | HIGH | Fixed | `CVE-2025-47273` |
| API (intermediate installer SBOM) | MEDIUM | Fixed | `CVE-2026-59890` |
| API (intermediate installer SBOM) | LOW | Fixed | `GHSA-xmj3-9gf7-h52w` |

## PostgreSQL scanner residuals

The updated PostgreSQL 17.12 production image explicitly removes `/usr/local/bin/gosu` and starts directly as UID 70. Scout still reports the 66 advisories because its metadata includes the inherited layer. All 66 SARIF locations were `/usr/local/bin/gosu`. The running container confirmed `gosu` was absent and reported UID 70. This is an accepted runtime-exposure mitigation for the local audit; a later upstream image with a patched or removed binary would also resolve the lower-layer detections. Recheck before publication.

| Severity | Status | Advisory IDs |
| --- | --- | --- |
| CRITICAL | Accepted (runtime binary absent) | `CVE-2026-78663`, `CVE-2026-39821`, `CVE-2026-56857`, `CVE-2025-68121` |
| HIGH | Accepted (runtime binary absent) | `CVE-2025-58187`, `CVE-2025-58188`, `CVE-2025-61723`, `CVE-2025-61725`, `CVE-2025-61726`, `CVE-2025-61729`, `CVE-2026-25679`, `CVE-2026-32280`, `CVE-2026-32281`, `CVE-2026-32283`, `CVE-2026-33811`, `CVE-2026-33814`, `CVE-2026-33818`, `CVE-2026-39820`, `CVE-2026-39836`, `CVE-2026-42499`, `CVE-2026-42504`, `CVE-2026-56853`, `CVE-2026-56859`, `CVE-2026-56862`, `CVE-2026-56866`, `CVE-2026-78659`, `CVE-2026-78660`, `CVE-2026-78667`, `CVE-2026-78669`, `CVE-2026-94439`, `CVE-2026-94440`, `CVE-2026-97031`, `CVE-2026-97032`, `CVE-2026-97044`, `CVE-2026-97047`, `CVE-2026-97048`, `CVE-2026-39822` |
| MEDIUM | Accepted (runtime binary absent) | `CVE-2025-58183`, `CVE-2025-47912`, `CVE-2025-58185`, `CVE-2025-58186`, `CVE-2025-58189`, `CVE-2025-61724`, `CVE-2025-61730`, `CVE-2026-39825`, `CVE-2026-42505`, `CVE-2026-42507`, `CVE-2026-32288`, `CVE-2026-56860`, `CVE-2026-97049`, `CVE-2026-97054`, `CVE-2026-27142`, `CVE-2026-32289`, `CVE-2026-39823`, `CVE-2026-39826`, `CVE-2026-56858`, `CVE-2026-94448`, `CVE-2026-97030`, `CVE-2026-32282`, `CVE-2025-61727`, `CVE-2025-61728`, `CVE-2026-27145`, `CVE-2026-111943` |
| LOW | Accepted (runtime binary absent) | `CVE-2026-27139`, `CVE-2026-39824`, `CVE-2026-97053` |

## Open Caddy findings

The latest official `caddy:alpine` and `caddy:2.11-alpine` tags returned the same digest; the binary reports v2.11.9. Changing to the newer Alpine branch removed the reported OS findings while retaining the upstream static Caddy binary. The remaining findings are in compiled Go dependencies, requiring an upstream Caddy rebuild or a separately reviewed, compatible replacement. Go-module fixed versions in the report do not establish that a fixed Caddy binary exists. No release gate is approved while these high-severity findings remain open.

| Advisory | Severity | Component | Scanner-reported fixed version | Status |
| --- | --- | --- | --- | --- |
| CVE-2026-116587 | HIGH | github.com/go-jose/go-jose/v3@3.0.5 | not fixed | Open |
| CVE-2026-116591 | HIGH | github.com/klauspost/compress@1.20.1 | 1.20.2 | Open |
| CVE-2026-78661 | HIGH | golang.org/x/net@0.60.0 | 0.62.0 | Open |
| CVE-2026-97044 | HIGH | golang.org/x/net@0.60.0 | 1.27.5 | Open |
| CVE-2026-97047 | HIGH | golang.org/x/net@0.60.0 | 1.27.5 | Open |
| CVE-2026-97048 | HIGH | stdlib@1.27.3 | 1.27.5 | Open |
| CVE-2026-97050 | HIGH | stdlib@1.27.3 | 1.27.5 | Open |
| CVE-2026-116585 | MEDIUM | github.com/go-jose/go-jose/v3@3.0.5 | not fixed | Open |
| CVE-2026-116586 | MEDIUM | github.com/go-jose/go-jose/v3@3.0.5 | not fixed | Open |
| CVE-2026-128085 | MEDIUM | go.opentelemetry.io/otel/sdk/log@0.22.0 | 1.47.0 | Open |
| CVE-2026-128086 | MEDIUM | go.opentelemetry.io/otel@1.46.0 | 1.47.0 | Open |
| CVE-2026-97045 | MEDIUM | golang.org/x/net@0.60.0 | 0.62.0 | Open |
| CVE-2026-97049 | MEDIUM | stdlib@1.27.3 | 1.27.5 | Open |
| CVE-2026-97054 | MEDIUM | stdlib@1.27.3 | 1.27.4 | Open |
| CVE-2026-97053 | LOW | stdlib@1.27.3 | 1.27.5 | Open |
| GHSA-6mp9-8xrw-74r4 | UNSPECIFIED | github.com/go-jose/go-jose/v3@3.0.5 | not fixed | Open |
| GHSA-rqrp-8cg2-5958 | UNSPECIFIED | github.com/go-chi/chi/v5@5.4.0 | 5.5.0 | Open |
| GO-2026-5932 | UNSPECIFIED | golang.org/x/crypto@0.57.0 | 0.58.1-0.20261009181718-2f1f834330b2 | Open |
