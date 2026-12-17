#!/bin/zsh
# Lock main on GitHub: changes only by pull request, owner approval required (CODEOWNERS), no force-push or deletion.
# Needs GitHub Pro (or a public repository) for a private repository. Run once: scripts/protect_main.sh
set -euo pipefail
REPO=${1:-shruthivenky-0207/ftir-research-platform}
gh api -X POST "repos/$REPO/rulesets" --input - <<'JSON'
{
  "name": "protect-main",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 1,
      "require_code_owner_review": true,
      "dismiss_stale_reviews_on_push": true,
      "require_last_push_approval": true,
      "required_review_thread_resolution": false
    }}
  ],
  "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]
}
JSON
echo "main is protected on $REPO"
