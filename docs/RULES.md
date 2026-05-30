# OCFix Rule Schema

Rules are YAML files under `rules/`. They are active by default and must be conservative: a rule can prioritize probes and describe a manual fix path, but it must not execute repairs.

## Required Fields

```yaml
id: stable-rule-id
title: Human readable title
category: technical-category
priority: high
risk: medium

triggers:
  any:
    - "one of these terms may match"
  all:
    - "all of these terms must match"
  context:
    - "context term such as openclaw"

probes:
  - npm_package

recommended_fix:
  type: manual-review
  summary: Explain the safe next step without implying execution.

tests:
  positive:
    - name: should match
      text: "OpenClaw failed: Cannot find package 'matrix-js-sdk'"
  negative:
    - name: should not match
      text: "A generic Node script failed: Cannot find package 'matrix-js-sdk'"
```

## Rule Candidates

`ocfix propose-rule` writes inactive candidates under `memory/rule_candidates/`. Candidates use the same schema as active rules and must also include explicit false-positive risks:

```yaml
false_positive_risks:
  - "May match unrelated package-manager logs outside the target app."
```

Candidates are validated before they are saved. Missing tests, broad trigger definitions or missing false-positive risks fail the command instead of creating an incomplete candidate.

Promote a candidate only after review:

```bash
.venv/bin/python ocfix.py promote-rule candidate-id --json
.venv/bin/python ocfix.py promote-rule candidate-id --confirm
```

Promotion validates the candidate schema, embedded positive/negative tests and false-positive risks. Without `--confirm`, promotion is a dry-run. Existing active rules are not overwritten unless `--force` is provided.

## Validation

Run the local rule harness:

```bash
.venv/bin/python ocfix.py test-rules
.venv/bin/python ocfix.py test-rules --json
```

The harness validates required fields, allowed priority/risk values, trigger structure, recommended fix summary and embedded positive/negative examples. Every active rule should include at least one positive and one negative case.

The active catalog currently covers npm dependency resolution, Node ESM/CJS mismatches, service state, port conflicts, permissions, disk space, Ollama missing models, Nextcloud maintenance mode and Matrix appservice configuration mismatches.
