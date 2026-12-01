# LRS-NeuralBlitz

**Status: pre-production research and development — not a deployed or certified AI product.**

LRS-NeuralBlitz is a repository of experimental AI and software-engineering projects, including an actively tested **NeuralBlitz VS Code extension**, a **Python FastAPI gateway prototype**, and a **local telemetry Compose configuration**. Repository presence does not establish working integration, scientific validity, benchmark performance, production security, or deployment readiness.

The former ~2,900-line README mixed executable interfaces, sketches, numerical performance claims, scientific hypotheses, and future goals without sufficient evidence. It has been [preserved as unverified historical material](docs/history/README-legacy-2026-11-21.md), not discarded. Read the [claim-by-claim audit and evidence requirements](docs/readme-claim-audit.md) before relying on historical descriptions.

## What is actually checked

| Surface | Evidence available in this repository | Boundary |
| --- | --- | --- |
| VS Code extension | `package.json` defines three language IDs (`nbcl`, `reflexaellang`, `lon`), eleven commands, two contributed tree views, and an inline debug adapter; TypeScript compilation, lint, and offline regression tests run in CI | Real VS Code Extension Host operation and authenticated NBOS integration are **not yet certified** |
| VSIX packaging | A [GitHub Actions workflow](.github/workflows/vscode-vsix-candidate.yml) bundles the extension, creates a minimal pre-release candidate, verifies its contents, and records SHA-256 integrity metadata | A downloadable CI test artifact is **not** Marketplace publication or a production release |
| Python gateway | `main.py` contains seven declared FastAPI routes, including authenticated negative NBOS capability discovery; CI installs a [version-pinned ASGI environment](gateway/requirements-pinned.txt), sends authenticated ASGI requests, and starts a **real Uvicorn loopback process** for HTTP smoke testing | Token-gated **local prototype only**; [NBOS route contracts do not match](docs/gateway-nbos-boundary.md), and full NBCL execution, production identity, TLS and deployment remain unverified |
| Read-only NBOS reference adapter | A separate, opt-in [`gateway/nbos_reference.py`](gateway/nbos_reference.py) process executes `/status`, `/help`, deterministic bounded integer `/calc` and short prevalidated inline programs with up to eight **ephemeral per-request registers**, plus separately authorized **expiring reference sessions** (in-memory by default; opt-in owner-only SQLite WAL persistence with restart tests and a transaction-coupled, locally verifiable mutation journal); Python ASGI, SQLite restart smoke and real Node Axios-to-Uvicorn tests cover their advertised operations | **No agent boot, arbitrary NBCL or file execution, debugger, LRS integration or production deployment**; see [exact scope](docs/nbos-readonly-reference.md) and [experimental session limits](docs/nbos-reference-sessions.md) |
| Telemetry configuration | `docker-compose.yml` defines five default services (InfluxDB, TimescaleDB, Prometheus, Grafana, Node Exporter) and an explicitly opt-in, privileged cAdvisor profile; CI checks both profiles and loopback port bindings | Services have **not** been verified as a production deployment; image pinning, cAdvisor privileges, and previously committed credential rotation require work |
| Other research directories | Source trees and proposals exist under folders such as `neuralblitz-v50/`, `iot_mesh_system/`, `voice_interface/` and `edge_computing/` | Presence of a directory or example does **not** establish implementation completeness, accuracy, performance, or hardware compatibility |

This is a **source-backed inventory**, not a claim that every module has been installed, executed, or benchmarked. The documentation [evidence audit](docs/readme-claim-audit.md) explains exactly what was checked and what remains untested.

## VS Code extension development

Requirements: a compatible Node/Bun development environment; the VS Code extension declares `engines.vscode: ^1.80.0`. CI uses locked Bun dependencies and a test runner with mocked VS Code APIs.

~~~sh
git clone https://github.com/NeuralBlitz/LRS-NeuralBlitz.git
cd LRS-NeuralBlitz
bun install --frozen-lockfile
bun run compile
bun run lint
bun run test
~~~

Editor language support and command contributions are defined in `package.json` and implemented under `src/`. The NBOS client starts with **no configured backend endpoint** and refuses network actions until a compatible server URL is explicitly set in **User settings** (not workspace settings). Supported transport is HTTPS or loopback HTTP; do not point it at the unrelated Python gateway, cAdvisor or other port-8080 services. To provision a token without storing it in settings, run the **NeuralBlitz: Save NBOS Bearer Token Securely** command; clear it using **NeuralBlitz: Clear Stored NBOS Bearer Token**. These commands use VS Code SecretStorage; they do **not** create a working backend. **Full NBCL program execution is not implemented.** CI exercises the **actual NBOS Axios client** against the incompatible main gateway as a *negative interoperability test*, and against a separate [read-only reference process](docs/nbos-readonly-reference.md) as a narrowly scoped positive test. Only the [bounded NBCL subset](docs/nbcl-bounded-execution.md) (`/status`, `/help`, `/calc` and small inline programs with **nonpersistent local integer registers**) executes in the opt-in reference process; agent boot, general NBCL, file execution and debugging remain unavailable. The separate [reference session API](docs/nbos-reference-sessions.md) provides time-limited per-session register persistence with an independent secret and version checks. An explicitly configured local SQLite WAL mode adds tested process-restart recovery, serialized same-host writes and a bounded [mutation-audit hash chain](docs/nbos-sqlite-audit.md) with offline verification, plus an [operator-exported retained checkpoint](docs/nbos-audit-checkpoints.md) to detect rollback or coherent rewrites of checkpointed history. A separately installed, **offline [Ed25519 signing tool](docs/nbos-signed-checkpoints.md)** adds encrypted private-key signing and verification against an explicitly trusted public key. **Key distribution, immutable remote retention and continuous verification remain manual/unimplemented**; these features do not establish production identity, multi-host availability or agent sessions. The VS Code execution output intentionally logs only bounded completion/refusal/stop summaries—not source text, returned backend JSON, or untrusted exception messages—to reduce accidental secret disclosure. See [protocol compatibility](docs/gateway-nbos-boundary.md).

To inspect the **unpublished** test VSIX candidate, open the [VSIX release-candidate workflow](https://github.com/NeuralBlitz/LRS-NeuralBlitz/actions/workflows/vscode-vsix-candidate.yml), select a successful run from an approved commit, and review the artifact and checksum. See [candidate packaging and test-install instructions](docs/vscode-candidate-packaging.md). Do not treat this candidate as a verified production release.

## Gateway API prototype

`main.py` defines the following **source-level** HTTP routes, which are not represented here as authenticated production services:

| Method | Path |
| --- | --- |
| GET | `/` |
| GET | `/api/integration/status` |
| GET | `/nbos/v1/capabilities` |
| GET | `/api/cognitive/status` |
| POST | `/api/cognitive/analyze` |
| GET | `/api/multi-agent/status` |
| POST | `/api/multi-agent/execute-workflow` |

Only the root `main.py` gateway is counted in the route table above. The separate optional [read-only protocol reference](docs/nbos-readonly-reference.md) runs on its own port, with its own authenticated discovery and exactly three advertised operations; it does not implement an NBCL engine.

The authenticated `GET /nbos/v1/capabilities` endpoint explicitly returns `protocol: "nbos/1"`, `compatible: false` and no supported operations. The VS Code client requires a compatible versioned response and per-operation declaration **before** sending NBCL source, commands or debug requests. A discovery response does not establish backend trust or execution capability. The gateway remains intentionally incompatible.

The gateway now avoids automatic OpenCode subprocess probing and keeps benchmark/enterprise module imports behind explicit experimental opt-in. These modules are not required for local status and are **not** deployed as production services. See the [pinned LRS dependency review](docs/audits/lrs-submodule-runtime-compatibility.md).

The multi-agent execution route explicitly **does not execute tasks**. It rejects unavailable components (HTTP 503), invalid task lists (HTTP 400), and otherwise reports that the executor is not implemented (HTTP 501). Any earlier example describing successful workflow execution through this route is outdated. See [workflow implementation status](docs/multi-agent-workflow-status.md).

There is **no repo-wide verified coverage percentage**, no supported assurance of JWT/RBAC or multi-cloud deployment, and **no real external backend/production-service integration test**. CI does now exercise the actual ASGI app with a local development Bearer token. See the [gateway installation and authentication contract](gateway/README.md).

## Local telemetry configuration

The root `docker-compose.yml` is a **development configuration**, not a hardened deployment recipe. Published ports default to `127.0.0.1`, and database/dashboard secrets must be supplied through environment values. The Compose policy tests verify configuration shape with disposable CI values; they do **not** start containers or inspect live authentication. Privileged cAdvisor is **disabled by default** and only enabled through `docker compose --profile host-metrics up -d` on trusted local hosts.

Before even considering external exposure or production use, read [deployment security](docs/security-deployment.md) and the [Compose security baseline](docs/compose-security-baseline.md). cAdvisor privileges, mutable image references, operational secret rotation, and runtime hardening remain unresolved.

## Reproducible checks

~~~sh
# Check source-backed README statements and all local Markdown links
python3 scripts/check_readme_contract.py

# Python contracts and HTTP/ASGI integration (separate Python environment recommended)
python3 -m pip install -r gateway/requirements-pinned.txt
python3 -m unittest discover -s tests -p 'test_*.py' -v

# VS Code extension compilation, lint, and mocked regression checks
bun run compile
bun run lint
bun run test
~~~

The Compose security checker additionally requires Docker Compose and uses disposable interpolation values:

~~~sh
python3 scripts/check_compose_security.py
~~~

CI reports reflect *specific checks at a particular commit*, not universal system validation. See [production quality gates](.github/workflows/production-gates.yml) and [production readiness](docs/production-readiness.md).

## Research claims and evidence policy

The historical README includes ambitious statements concerning artificial consciousness, quantum computation, post-quantum cryptography, brain-computer interfaces, large-scale IoT/edge performance, differential privacy, and enterprise readiness. None should be interpreted as measured or independently validated merely because an example, class, configuration, or study title appears in this repository.

To promote a claim into the supported README, require: a precise definition, relevant tracked implementation, reproducible test or experiment, declared dependencies/hardware/data, recorded results with provenance, failure cases, and review appropriate to the scientific or security consequence. Claims that cannot currently be tested remain **research hypotheses or intended directions**.

The [legacy claim inventory](docs/audits/readme-legacy-claim-inventory.tsv) preserves extracted original prose assertions with line numbers; **unverified does not mean disproved**. The source archive remains available for systematic follow-up.

## Root-level source and research inspection

The root includes 110 tracked entries spanning code, research specifications,
metadata, binary artifacts, a symlink and a Gitlink. The
[filename-indexed root review](docs/audits/root-review-findings.md) and
[110-entry evidence register](docs/audits/root-file-review.csv) record what
was inspected, defects found, and the limits of verification. A passing source
scan is **not** equivalent to running or independently validating every
subsystem. The [reproducible root review check](scripts/check_root_review.py)
requires source-hash updates after any root-level change.

The root `index.js` is **not an HTTP application**. Running `node index.js`
intentionally exits with a diagnostic message rather than implying a server
started. Replit does not advertise an autoscaled deployment or HTTP port.
The tested VS Code extension and optional experimental Python gateway are
separate components; neither is made production-ready by this root entry point.

## Documentation and contributing

The [root-file review register](docs/audits/root-file-review-register.md) identifies each of the 110 baseline tracked root entries and its verification limits. The [repository-wide audit](docs/audits/repository-wide-inspection.md) covers nested files at an inventory/structural level, **not** automatic proof that they work.

**Replit status:** The old autoscale configuration invoked a metadata-only Node entry point. The root Replit development command now reports that no deployable root HTTP app exists; it is not a production launch path. Stage-cluster figures in the repository are hypothetical arithmetic simulations, not measured deployment counts.

Start with the [documentation index](docs/README.md), [product release gates](docs/production-readiness.md), [README evidence audit](docs/readme-claim-audit.md), [extension activation contract](docs/extension-activation-contract.md), [debugger execution contract](docs/debugger-execution-contract.md), and [VSIX candidate packaging guide](docs/vscode-candidate-packaging.md).

Use [GitHub Issues](https://github.com/NeuralBlitz/LRS-NeuralBlitz/issues) for reproducible defects and missing evidence. A substantive product-capability claim needs a testable pull request, not just updated marketing copy.

**License:** [MIT](LICENSE). The repository is evolving; verify the latest commit and CI run before relying on it.
