# [FN-99] Finishing and opening the repository

## Type
Functional · closing · **security**

## Description
Bring agent-desk to a state a stranger can install, understand and contribute to, then make the repository public.

## Requirements
- README for a cold reader: what it is (with a photo or GIF of the console approving a prompt), status (v1 for macOS; Turing driver experimental on macOS), supported hardware table, install, `setup`, `install-hooks`, `service install`, how to write a driver or view, license.
- `CONTRIBUTING.md` with the plugin groups and the check command.
- Header art at 1200×630 in `docs/header.png`.
- Security pass: `gitleaks git . -v` and `gitleaks dir . -v` clean; socket and virtual-display protections re-verified; no raw commands in logs; no telemetry leaves the machine by default.
- Planning text (`DISCOVERY.md`, `SPECS.md`, `issues/`) reviewed for private names, paths and infrastructure before going public.
- `make check` green on a fresh clone. Then flip the repository to public.

## Acceptance Criteria
- [ ] README and CONTRIBUTING written for someone with no context
- [ ] Header art present
- [ ] Both gitleaks scans clean
- [ ] Planning documents contain no private project names or paths (grep list in the issue's verification)
- [ ] Fresh-clone `make check` green
- [ ] Repository public with the MIT license

## Dependencies
- Every other issue
