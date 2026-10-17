# [FN-12] "Always allow" with two-step confirmation

## Type
Functional · **security**

## Description
Claude Code sends `permission_suggestions` with a request (for example, an allow rule for `pnpm test:*`). Accepting one makes a permanent rule, so it must never take a single press.

## Requirements
- Approval view: knob press on a request that has suggestions opens the PP-01 confirmation frame with the rule shown verbatim (tool, rule content, destination).
- `1 CONFIRM` sends `allow` with `updatedPermissions` set to exactly that suggestion; `2 BACK` returns without deciding. Any other input or 15 s without input cancels the confirmation.
- Only rules Claude Code suggested can be accepted; the console never composes a rule.
- Logged as `always_allow` with the rule (rules are not secrets; the raw command still is not logged).
- Available on the virtual display under the same token rules.

## Acceptance Criteria
- [ ] One press never produces `updatedPermissions` (test every input sequence of length one)
- [ ] Confirm sends exactly the suggested entry; back and timeout send nothing
- [ ] A request with `permission_suggestions: null` offers no always-allow path
- [ ] `make check` green

## Dependencies
- FN-06
