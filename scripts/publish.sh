#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?}" "${REPOSITORY:?}" "${EXPECTED_ACCOUNT:?}" "${GH_REPO:?owner/repo}" "${RUN_ID:?Actions run ID}"
export AWS_PROFILE="${DEPLOY_PROFILE:-sandbox}"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
[[ "$(aws --profile "$AWS_PROFILE" sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT" ]] || { echo 'Account mismatch' >&2; exit 1; }
state=$(git status --porcelain)
[[ -z "$state" ]] || { echo 'Dirty checkout' >&2; exit 1; }
sha=$(git rev-parse HEAD)
run=$(gh run view "$RUN_ID" -R "$GH_REPO" --json headSha,headBranch,conclusion,event,workflowName \
  --jq '[.headSha,.headBranch,.conclusion,.event,.workflowName] | join(" ")')
[[ "$run" == "$sha main success push Verify demo" || "$run" == "$sha main success workflow_dispatch Verify demo" ]] || { echo 'Run mismatch' >&2; exit 1; }
repo=$(aws --profile "$AWS_PROFILE" ecr describe-repositories --region "$AWS_REGION" --repository-names "$REPOSITORY" --query 'repositories[0].repositoryUri' --output text)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
gh run download "$RUN_ID" -R "$GH_REPO" -n "demand-$sha" -D "$tmp/image"
aws --profile "$AWS_PROFILE" ecr get-login-password --region "$AWS_REGION" |
  skopeo login --authfile "$tmp/auth.json" --username AWS --password-stdin "${repo%%/*}" >&2
skopeo copy --dest-authfile "$tmp/auth.json" --digestfile "$tmp/digest" \
  "docker-archive:$tmp/image/demand.tar" "docker://$repo:$sha-$RUN_ID" >&2
digest=$(cat "$tmp/digest")
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
printf '%s@%s\n' "$repo" "$digest"
