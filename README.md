# OCFix

OCFix is a local-first AI operations agent for diagnosing self-hosted infrastructure problems.

The current implementation focuses on OpenClaw incidents. It collects read-only evidence from local logs, configs, versions, services, npm package metadata and running processes, combines that evidence with YAML diagnostic rules, optional local RAG search and optional upstream research, then writes a traceable Markdown diagnosis report.

## Why this project exists

Self-hosted systems fail in ways that are hard to debug quickly: stale packages, missing npm modules, changed upstream behavior, config drift, process mismatches and noisy logs. OCFix is designed to turn those scattered signals into a structured diagnosis and a conservative fix plan without blindly mutating the host.

## Status & capabilities at a glance

| Capability | Current state |
|---|---|
| Read-only evidence probes | **35** registered |
| YAML diagnostic rules | **10+** validated failure-pattern rules |
| Retrieval | Local RAG over FAISS with hybrid search |
| Determinism boundary | Deterministic rule matching kept separate from non-deterministic LLM reasoning |
| Output | Traceable Markdown report + JSON sidecars + structured fix plan |
| Safety | Risk classification, approval gates, dry-run by default, audit logging |
| Stack | Python, Typer, LangGraph, LangChain, Ollama, SQLite, FAISS, Rich |

## Current capabilities

- **Read-only local probes:** Inspect versions, services, sessions, configs, npm metadata, process state and module resolution.
- **Rule-based diagnosis:** Match YAML rules against the current incident state and prioritize useful probes.
- **Agentic orchestration:** Use a LangGraph flow to collect context, extract signatures, run probes and build reports.
- **Local-first AI:** Use Ollama models and local embeddings instead of requiring a hosted LLM API.
- **Optional RAG:** Index and search reports, verification files, rules, rule candidates, web cache, sessions and configs.
- **Optional upstream intelligence:** Query allowlisted OpenClaw/GitHub/npm/docs sources when explicitly enabled.
- **Traceability:** Store reports, checkpoints, LLM traces, web cache entries, verifications and rule candidates locally.
- **Structured fix plans:** Write machine-readable `.fix-plan.json` files next to Markdown reports.
- **Safety evaluation:** Classify planned commands, require approval for risky actions and audit `apply` attempts.
- **Privacy baseline:** Redact common secret patterns before sensitive text is written into reports or observations.

## Safety model

OCFix is read-only by default.

It currently diagnoses and recommends; it does not automatically run risky repairs. Probes are registered with metadata such as kind, read-only status, web requirement, risk level and timeout. Web access is disabled by default and must be enabled via CLI flag or environment variable.

The current Safety/Approval layer validates structured fix plans, classifies command risk, blocks approval-required work without the exact plan ID and records audit events. `apply` still does not execute commands; approved plans remain dry-run until rollback and execution policy are implemented.

## Project layout

```text
ocfix.py                  CLI entrypoint
cli.py                    Typer CLI commands
graph.py                  LangGraph diagnosis workflow
ocfix_probes.py           ProbeSpec, probe runner and probe result helpers
ocfix_types.py            Typed state/result structures
probes/registry.py        Probe registry and registered probe catalog
probes/local.py           Local read-only OpenClaw probes
probes/web.py             Optional upstream/web probes
rules.py                  YAML rule loading and matching
rules/                    Diagnostic rule catalog
reports.py                Markdown report generation and report verification helpers
fix_plan.py               Structured JSON fix-plan builder
actions.py                Safety policy, approval evaluation and action audit helpers
rag/index.py              SQLite/optional FAISS RAG indexing
rag/search.py             Hybrid RAG search
common.py                 Redaction, command execution, file/path helpers
config.py                 Environment-based configuration
docs/                     Architecture, demo script, case study and security/privacy notes
examples/                 Synthetic fixtures and sanitized example artifacts
```

## Requirements

- Python 3.12+
- A project virtual environment at `.venv/`
- Ollama if LLM-backed diagnosis, report verification or RAG embeddings are used
- Node/npm/OpenClaw only for the OpenClaw-specific probes

## Installation

Create or reuse the project venv, then install the project in editable mode.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev,faiss]"
cp .env.example .env
```

If FAISS is not needed, install without the optional FAISS extra:

```bash
.venv/bin/python -m pip install -e ".[dev]"
```

## Configuration

Start from `.env.example` and adjust values locally in `.env`.

Important defaults:

- `OCFIX_ENABLE_WEB=0` keeps upstream/web probes disabled by default.
- `OCFIX_WEB_MODE=live` controls web fetch behavior; use `offline` or `cached-only` for stricter runs.
- `OCFIX_ALLOWED_WEB_HOSTS` controls the HTTPS host allowlist for upstream/web probes.
- `OCFIX_ENABLE_RAG=0` keeps local RAG disabled by default.
- `OCFIX_SCAN_ROOTS` optionally restricts local search probes to explicit roots.
- `OCFIX_MODEL` selects the Ollama chat model used for report generation.
- `OCFIX_EMBEDDING_MODEL` selects the Ollama embedding model used for RAG indexing/search.
- `OCFIX_HOME` controls where reports, traces, checkpoints, web cache and RAG state are stored.
- `OCFIX_GITHUB_TOKEN` is optional and should never be committed.

Security and privacy details, including trace policy, web allowlist behavior and redaction scope, are documented in [docs/SECURITY_PRIVACY.md](docs/SECURITY_PRIVACY.md).

## Quick start

List all registered probes:

```bash
.venv/bin/python ocfix.py list-probes
.venv/bin/python ocfix.py list-probes --target ollama
.venv/bin/python ocfix.py targets --json
```

Check local environment readiness:

```bash
.venv/bin/python ocfix.py doctor
.venv/bin/python ocfix.py doctor --json
```

Initialize a local `.env` and runtime directories:

```bash
.venv/bin/python ocfix.py init --profiles default,public
.venv/bin/python ocfix.py init --target openclaw --fixture-dir examples/fixtures/openclaw-npm-missing --force
```

Show recent reports, RAG stats, rules and action audit events:

```bash
.venv/bin/python ocfix.py status
.venv/bin/python ocfix.py status --json
```

Validate active diagnostic rules:

```bash
.venv/bin/python ocfix.py test-rules
```

Run a local read-only diagnosis without web or RAG:

```bash
.venv/bin/python ocfix.py diagnose "OpenClaw fails to start and reports a missing npm module"
```

Enable local RAG for a diagnosis:

```bash
.venv/bin/python ocfix.py diagnose "OpenClaw Matrix plugin cannot load matrix-js-sdk" --rag
```

Enable upstream OpenClaw research explicitly:

```bash
.venv/bin/python ocfix.py diagnose "OpenClaw plugin fails after upgrade" --web
```

Run only upstream intelligence probes:

```bash
.venv/bin/python ocfix.py upstream-check
```

Run the built-in offline demo against synthetic fixture data:

```bash
.venv/bin/python ocfix.py demo npm-missing-dependency --no-show-report
```

Run the full diagnosis graph against a fixture directory:

```bash
.venv/bin/python ocfix.py diagnose "OpenClaw Matrix plugin cannot load matrix-js-sdk" --fixture-dir examples/fixtures/openclaw-npm-missing
```

## RAG workflow

Build or update the local RAG index:

```bash
.venv/bin/python ocfix.py rag-index --sources reports,rules,web-cache
```

Search the local RAG index:

```bash
.venv/bin/python ocfix.py rag-search "missing matrix-js-sdk" --top-k 5
```

Show RAG index status:

```bash
.venv/bin/python ocfix.py rag-stats
```

Rebuild the optional FAISS index from SQLite:

```bash
.venv/bin/python ocfix.py rag-rebuild-faiss
```

## Report workflow

After `diagnose`, OCFix writes a Markdown report, a sibling `.report.json` and a sibling `.fix-plan.json` under the configured reports directory.

Show the latest structured fix plan and derived safety evaluation:

```bash
.venv/bin/python ocfix.py plan
```

Validate and audit a fix plan without approval:

```bash
.venv/bin/python ocfix.py apply reports/<generated>.fix-plan.json
```

If the plan requires approval, this exits blocked and prints the required plan ID. Passing `--approve <plan-id>` changes the result to dry-run only; OCFix still does not execute commands.

Show recent action audit events:

```bash
.venv/bin/python ocfix.py actions-log
```

Review the latest report with the LLM reviewer:

```bash
.venv/bin/python ocfix.py verify-report
```

Generate a conservative YAML rule candidate from the latest report:

```bash
.venv/bin/python ocfix.py propose-rule
```

## Current limitations

- OCFix is currently optimized for OpenClaw rather than general self-hosted infrastructure.
- The `doctor`, `init` and `status` commands cover basic operator readiness.
- The `demo` command currently covers the synthetic OpenClaw missing npm dependency case.
- Reports include structured evidence IDs and JSON diagnosis output, and `verify-report` uses the sibling `.report.json` when available.
- Risky repair execution is intentionally not implemented yet; `apply` validates, blocks/dry-runs and audits only.
- Test coverage exists for core parser/rule/redaction/probe-runner/fixture behavior and is still being expanded.
- Secret redaction is useful as a baseline but not a formal privacy guarantee.

## License

Licensed under the MIT License.
