# OCFix Architecture

OCFix is a local-first AI operations agent for diagnosing self-hosted infrastructure. The current target is OpenClaw, with the architecture shaped so additional targets can add probes, rules and documentation providers later.

```mermaid
flowchart TD
    CLI[Typer CLI: ocfix.py] --> Graph[LangGraph diagnosis graph]
    Graph --> Context[collect_context]
    Graph --> Signature[extract_signature]
    Graph --> Rules[match_rules]
    Graph --> RAG[optional local RAG]
    Graph --> Investigation[investigate + run_probes]
    Graph --> Report[Markdown report + JSON fix plan]
    Report --> Actions[Safety action evaluation]

    Context --> LocalProbes[read-only local probes]
    Investigation --> LocalProbes
    Investigation --> WebProbes[optional web/upstream probes]
    Rules --> RuleCatalog[YAML rule catalog]
    RAG --> RagStore[SQLite / optional FAISS index]
    Report --> ReportsDir[reports/]
    Actions --> AuditLog[actions/ audit log]
```

## Core Flow

1. The CLI builds an `OCFixState` from the user problem, flags and optional fixture paths.
2. `graph.py` collects baseline context, extracts a fault signature, loads optional RAG context, matches YAML rules and runs selected probes.
3. Probes return structured observations. Probe failures are captured as observations instead of crashing the run.
4. `reports.py` writes a Markdown diagnosis and a sibling `.fix-plan.json`.
5. `actions.py` evaluates the fix plan against a safety policy, assigns risk and approval requirements, and audits `apply` attempts.

## Safety Boundaries

- Local diagnosis is read-only by default.
- Web research is opt-in with `--web`.
- RAG is opt-in with `--rag`.
- Fix plans are generated as proposed actions, not execution.
- `apply` currently validates and audits only. It never executes commands.
- Risky commands such as `npm install`, `systemctl restart`, `rm`, `mv`, `chmod`, `chown`, `apt` and Docker mutations require explicit approval and remain dry-run in the current implementation.

## Persistence

OCFix stores local runtime state below `OCFIX_HOME`:

- `reports/`: Markdown reports and `.fix-plan.json` files.
- `actions/`: approval and apply audit events.
- `state/`: LangGraph checkpoints and RAG SQLite state.
- `traces/`: optional LLM request/response traces.
- `web-cache/`: optional upstream research cache.
- `verifications/` and `rule-candidates/`: report review and rule promotion artifacts.

These runtime directories are ignored by git. The repository includes only synthetic fixtures and sanitized examples.

## Extension Points

- Add probes in `probes/local.py` or `probes/web.py`, then register them in `probes/registry.py`.
- Add rules as YAML files under `rules/`.
- Extend `FixPlanStep` and `actions.py` when moving from command evaluation to file, service and package actions.
- Add future target packs for Ollama, Nextcloud, Matrix and Anytype.
