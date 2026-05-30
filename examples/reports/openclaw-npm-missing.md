# Sanitized Example Report: OpenClaw Missing npm Dependency

## Scenario

OpenClaw fails during startup. The Matrix plugin cannot be loaded and the fixture log contains an `ERR_MODULE_NOT_FOUND` error for `matrix-js-sdk`.

This example is synthetic and contains no private user data.

## Evidence Summary

- Target: OpenClaw
- Failure class: `npm/module resolution`
- Expected missing package: `matrix-js-sdk`
- Read-only probes: `recent_sessions`, `configs`, `local_search`, `npm_package`, `node_module_resolution`, `package_dependency_check`, `rules`
- Matched rules: `matrix-js-sdk-missing`, `npm-missing-global-dependency`

## Diagnosis

The most likely cause is that the OpenClaw Matrix plugin imports `matrix-js-sdk`, but the package is not resolvable from the OpenClaw package context in the fixture.

## Fix Plan

OCFix proposes a medium-risk fix plan and marks it as approval-required. The plan is stored separately in `examples/action-plans/openclaw-npm-missing.fix-plan.json`.

No risky command was executed.

## Verification

After an approved repair, OCFix should rerun read-only module-resolution checks and inspect the OpenClaw logs for the previous error signature.
