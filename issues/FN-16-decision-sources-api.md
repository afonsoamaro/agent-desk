# [FN-16] Decision sources plugin API

## Type
Functional · **security** · contract

## Description
Let external integrations (a chat bot, a phone app, another machine) see pending requests and answer them, as plugins, without changing the core. The core stays the only hook; sources are additional ways to answer, and the first answer wins.

## Requirements
- Entry-point group `agent_desk.sources`. A source receives `permission_requested` / `permission_resolved` events and may submit a decision for a pending key.
- Decisions from a source are attributed (`by: source:<name>`) and logged.
- A source can never decide a request that is already resolved, and never one it was not shown.
- Sources run isolated from the host loop: a slow or failing source cannot delay the pad or the virtual display.
- Disabled by default; enabled per source in the config.
- A reference example source in `examples/` (for instance, a file-drop source used in tests), documented in `docs/plugins.md`.

## Acceptance Criteria
- [ ] Example source answers a request end to end in an integration test
- [ ] Late or unknown-key decisions from a source are rejected and logged
- [ ] A source that blocks for 10 s does not delay a console answer (test)
- [ ] Docs explain the contract with the schema from FN-03
- [ ] `make check` green

## Dependencies
- FN-05

## Checkpoint
sim: this is a public contract for third-party code that can approve commands.
