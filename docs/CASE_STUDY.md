# Case Study: OCFix Local-First AI Ops Agent

## Situation

Self-hosted infrastructure debugging often starts with scattered signals: logs in one directory, package metadata elsewhere, process state in the shell and upstream context in release notes or GitHub issues. For OpenClaw incidents, this made it easy to lose time repeating manual checks and hard to explain the diagnosis afterwards.

## Task

Build a local-first AI operations agent that can diagnose a realistic OpenClaw failure without relying on private production logs. The result needed to support local model workflows, traceability and a safety-first path toward repair automation.

## Action

I split the tool into a small CLI entrypoint and focused modules for graph orchestration, probes, rules, reports, RAG, web cache, state and action safety.

Key implementation choices:

- Used LangGraph to orchestrate context collection, signature extraction, rule matching, investigation, report generation and auto-indexing.
- Built read-only OpenClaw probes for sessions, configs, npm metadata, module resolution, local search, processes, services and upstream research.
- Added YAML diagnostic rules so common incidents can become deterministic and testable instead of purely prompt-driven.
- Added a synthetic fixture for an OpenClaw Matrix plugin failure caused by missing `matrix-js-sdk`.
- Added structured `.fix-plan.json` output next to the Markdown report.
- Added an action safety layer that classifies commands, requires explicit approval for risky actions and writes audit events.
- Kept repair execution disabled; `apply` validates and audits but remains dry-run.

## Result

The current demo can be run from a fresh checkout with the project virtual environment:

```bash
.venv/bin/python ocfix.py demo npm-missing-dependency --no-show-report
```

It produces:

- A reproducible Markdown report from synthetic data.
- A structured JSON fix plan.
- A medium-risk approval requirement for the proposed repair path.
- A safety evaluation that blocks `apply` without the exact plan ID.
- Unit tests covering state parsing, rules, redaction, probe runner behavior, fixtures, fix-plan generation and action safety.

## Technical Depth

OCFix is not a chatbot wrapper. It combines:

- Tool/probe selection through a graph workflow.
- Local evidence collection from operational surfaces.
- Rule-based diagnosis with a path toward a tested rule catalog.
- Optional local RAG over reports, rules, web cache, sessions and configs.
- Optional upstream intelligence through allowlisted sources.
- Structured state, reports, fix plans and action evaluations.
- A conservative safety model that separates diagnosis, planning, approval and execution.

## Trade-Offs

- The first target is OpenClaw, not all self-hosted software.
- The demo fixture prioritizes reproducibility over breadth.
- The action engine currently audits and blocks/dry-runs; real execution is intentionally not implemented yet.
- Secret redaction is a useful baseline, but not a formal privacy guarantee.

## Next Steps

- Add `ocfix doctor` for environment readiness checks.
- Add structured evidence IDs and JSON diagnosis reports.
- Expand the rule catalog and test harness.
- Add Ollama as the second target before broadening to Nextcloud, Matrix and Anytype.
- Implement carefully scoped execution only after rollback and backup policy are defined.
