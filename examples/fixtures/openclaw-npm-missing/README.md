# OpenClaw NPM Missing Fixture

Synthetic fixture for the `npm/module resolution` demo case.

It models an OpenClaw gateway startup failure where the Matrix plugin imports `matrix-js-sdk`, but the installed OpenClaw package metadata does not declare or install that dependency.

This fixture contains no private user data. It is intended for the future `--fixture-dir` or `demo` CLI flow.

Useful files:

- `problem.txt`: Demo incident prompt.
- `fixture.json`: Machine-readable fixture metadata.
- `state/openclaw/`: Synthetic OpenClaw state directory with configs, gateway log and session JSONL.
- `npm-global/lib/node_modules/openclaw/package.json`: Synthetic installed OpenClaw package metadata.
