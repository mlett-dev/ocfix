# OCFix 5-Minute Demo Script

This demo uses only the synthetic OpenClaw fixture in `examples/fixtures/openclaw-npm-missing`. It does not need private logs, live web access or Ollama.

## Goal

Show OCFix as a local-first AI Ops agent that can collect evidence, identify an npm/module-resolution fault, produce a structured fix plan and enforce a safety gate before repairs.

## Setup Check

```bash
.venv/bin/python ocfix.py --help
.venv/bin/python ocfix.py list-probes
```

What to say:

OCFix exposes a CLI around a LangGraph diagnosis flow. Probes are registered with metadata so the system can reason about what it is allowed to inspect.

## Run The Offline Demo

```bash
.venv/bin/python ocfix.py demo npm-missing-dependency --no-show-report --thread-id demo-public
```

Expected result:

- A Markdown report path under `reports/`.
- A sibling `.report.json`.
- A sibling `.fix-plan.json`.
- `expected_category` is `npm/module resolution`.
- `expected_package` is `matrix-js-sdk`.
- `fix_plan_risk` is `medium`.
- `fix_plan_requires_approval` is `true`.

What to say:

The fixture simulates OpenClaw failing during startup because the Matrix plugin cannot resolve `matrix-js-sdk`. OCFix runs deterministic read-only probes over synthetic sessions, configs, package metadata and module-resolution checks.

## Inspect The Plan

```bash
.venv/bin/python ocfix.py plan
```

What to point out:

- The plan has schema `ocfix.fix_plan.v1`.
- Steps are linked to matched diagnostic rules.
- The plan separates proposed fixes from read-only verification.
- Medium-risk work requires approval.

## Show The Safety Gate

```bash
.venv/bin/python ocfix.py apply reports/<generated>.fix-plan.json
```

Expected result:

- Exit code `2`.
- Status `blocked`.
- A plan ID in `approval_hint`.
- An audit entry under `actions/`.
- No command execution.

Then show the explicit approval path:

```bash
.venv/bin/python ocfix.py apply reports/<generated>.fix-plan.json --approve <plan-id>
```

Expected result:

- Status `dry_run`.
- `approved` is `true`.
- `execution_enabled` is still `false`.

What to say:

The key product decision is that approval is not the same as execution. The current implementation validates and audits, but it still refuses to mutate the host. That keeps the demo honest while establishing the safety boundary needed for future repair automation.

## Close

Use this summary:

OCFix collects local evidence, applies rules and optional RAG/upstream context, writes a traceable report and creates a machine-readable fix plan. The safety layer classifies actions, blocks risky work without explicit approval and records audit events.
