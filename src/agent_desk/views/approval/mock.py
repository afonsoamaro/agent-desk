"""Mock data for the approval frames. Raw tool inputs go through the real formatter."""

from dataclasses import replace

from agent_desk.views.approval.content import build_model, format_suggestion
from agent_desk.views.approval.model import ApprovalModel
from agent_desk.views.quota import MOCK, MOCK_STATES, Quota

SESSION = "billing-api"

_LONG_COMMAND = """set -euo pipefail
ENVS="staging production"
TAG=$(git describe --tags --always)
for env in $ENVS; do
  echo "deploying $TAG to $env"
  docker build -t registry.example.invalid/billing-api:$TAG .
  docker push registry.example.invalid/billing-api:$TAG
  curl -fsS -X POST "https://deploy.example.invalid/api/v2/environments/$env/releases?ref=$TAG&notify=true" \\
    -H "Authorization: Bearer $DEPLOY_TOKEN" \\
    -d @/Users/dev/projects/billing-api/infra/releases/manifests/very-long-directory-name/manifest-$env.json
  kubectl --context "$env" rollout status deploy/billing-api --timeout=300s
done
cat <<NOTES > release-notes.txt
Release $TAG
$(git log --oneline -n 20)
NOTES
./scripts/smoke.sh --env production --retries 3
rm -rf ./tmp/build-cache
git tag -f last-deployed $TAG
git push origin last-deployed --force
echo 'cleaning up'
docker image prune -f
unset DEPLOY_TOKEN
date -u +%FT%TZ >> deploy.log
echo done"""

_EDIT_OLD = "DEBUG = False\nALLOWED_HOSTS = []\nSESSION_TTL = 3600"
_EDIT_NEW = 'DEBUG = True\nALLOWED_HOSTS = ["*"]\nSESSION_TTL = 86400'

_MCP_INPUT: dict[str, object] = {
    "title": "Checkout fails when the cart has a discounted item",
    "body": "Steps to reproduce:\n1. Add a discounted item\n2. Open checkout",
    "labels": ["bug", "checkout"],
    "assignees": ["alex"],
    "milestone": 12,
    "priority": "high",
    "state": "open",
    "type": "defect",
    "project": "web-store",
    "component": "checkout",
    "estimate_hours": 6,
    "due_date": "2026-11-05",
    "notify": True,
    "fields": {"severity": "major", "customer_impact": "medium", "regression": True},
    "reporter": "pat",
}

SUGGESTION: dict[str, object] = {
    "type": "addRules",
    "rules": [{"toolName": "Bash", "ruleContent": "pnpm test:*"}],
    "behavior": "allow",
    "destination": "localSettings",
}


def _model(
    index: int, count: int, age: int, tool: str, tool_input: dict[str, object]
) -> ApprovalModel:
    return build_model(index, count, SESSION, age, tool, tool_input)


def mock_models(loc: str | None = None) -> dict[str, ApprovalModel | None]:
    """Frame name -> model (`None` is the empty state)."""
    short = _model(
        1,
        3,
        125,
        "Bash",
        {"command": "touch notes.txt", "description": "Create notes file"},
    )
    confirm = ApprovalModel(
        index=short.index,
        count=short.count,
        session_label=short.session_label,
        age_seconds=short.age_seconds,
        tool_name=short.tool_name,
        kind=short.kind,
        body=short.body,
        description=short.description,
        suggestion=format_suggestion(SUGGESTION, loc),
        confirming=True,
    )
    return {
        "short": short,
        "long": _model(
            2,
            3,
            40,
            "Bash",
            {"command": _LONG_COMMAND, "description": "Run the release pipeline"},
        ),
        "edit": _model(
            1,
            1,
            7,
            "Edit",
            {
                "file_path": "src/app/settings.py",
                "old_string": _EDIT_OLD,
                "new_string": _EDIT_NEW,
                "replace_all": True,
            },
        ),
        "mcp": _model(3, 3, 3725, "mcp__tracker__create_issue", _MCP_INPUT),
        "offer": replace(short, offer=True),
        "always-allow": confirm,
        "empty": None,
    }


def quota_frames(loc: str | None = None) -> dict[str, tuple[ApprovalModel, Quota]]:
    """The extra frames for the quota indicator: each state on the short request, and a long
    header (session and task) with the mock quota, to prove the indicator does not crowd it."""
    short = mock_models(loc)["short"]
    assert short is not None
    long_header = replace(
        short,
        session_label="checkout-redesign-feature-branch-experiment",
        description="Refactor the whole payment provider integration and its retry policy",
    )
    frames = {name: (short, quota) for name, quota in MOCK_STATES.items()}
    frames["quota-header"] = (long_header, MOCK)
    return frames
