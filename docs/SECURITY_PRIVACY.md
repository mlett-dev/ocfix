# Security And Privacy

OCFix is local-first, but it still reads operational evidence that may contain secrets. Treat reports, traces, checkpoints, web cache and RAG indexes as sensitive local artifacts.

## Local Artifacts

Runtime data is stored below `OCFIX_HOME`:

- `reports/`: Markdown reports, structured `.report.json` files and `.fix-plan.json` files.
- `traces/`: optional LLM request/response traces.
- `state/`: LangGraph checkpoints and local RAG SQLite/FAISS state.
- `web-cache/`: cached allowlisted upstream responses.
- `actions/`: apply/safety audit events.
- `rule-candidates/`: inactive rule candidates generated from reports.

These directories are ignored by git in this repo. Do not publish them without review.

## Trace Policy

`OCFIX_TRACE_LLM=1` records LLM prompts and responses to local trace files. This is useful for debugging and auditability, but prompts can include logs, configs and diagnosis context.

Set `OCFIX_TRACE_LLM=0` to disable LLM tracing. `OCFIX_TRACE_MAX_CHARS` caps each trace event after redaction. Redaction reduces accidental exposure risk; it is not a substitute for reviewing sensitive artifacts before sharing them.

## Web Policy

Web access is disabled by default with `OCFIX_ENABLE_WEB=0`. Live upstream checks run only when enabled through CLI flags or environment configuration.

`OCFIX_WEB_MODE` and `diagnose --web-mode` control fetch behavior:

- `offline`: never fetch from network.
- `cached-only`: return cached responses, including stale cache entries, but never fetch live.
- `live`: use fresh cache entries and fetch live on cache miss or stale cache.

Allowed hosts are controlled by `OCFIX_ALLOWED_WEB_HOSTS`. The default allowlist is:

- `api.github.com`
- `registry.npmjs.org`
- `docs.openclaw.ai`
- `raw.githubusercontent.com`

Only `https://` URLs are accepted by the web cache helpers. Responses are stored under `web-cache/` with TTL-based reuse.

## Scan Scope

Local search probes derive their default roots from configured OpenClaw state directories and package paths. Set `OCFIX_SCAN_ROOTS` or pass `--scan-roots` to restrict `local_search` to specific roots and their descendants.

An empty scan scope preserves the existing target-specific defaults. A non-empty scan scope is an allowlist: roots outside it are skipped.

## Redaction Scope

OCFix redacts common secret assignments, JSON/YAML secret keys, URLs with embedded credentials, Bearer tokens and PEM private-key blocks before truncating or storing sensitive excerpts.

Redaction is best-effort. Before sharing reports or traces publicly, prefer synthetic fixtures or sanitized examples from `examples/`.
