#!/usr/bin/env bash
# Exercise release control flow without reaching a daemon, cloud account or cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
unset DEPLOY_PROFILE
export GH_REPO=example/demo RUN_ID=42 EKS_CLUSTER=demo
export LOG="$tmp/log" AWS_REGION=us-east-1 EXPECTED_ACCOUNT=123456789012 REPOSITORY=demand
export DIGEST="sha256:$(printf '%064d' 1)"
cat > "$tmp/mock" <<'MOCK'
#!/usr/bin/env bash
echo "${0##*/} $*" >> "$LOG"
case "${0##*/} $*" in
  'aws --profile sandbox sts '*) echo 123456789012 ;;
  'aws --profile sandbox eks update-kubeconfig '*) exit 0 ;;
  'aws --profile sandbox ecr describe-repositories '*) echo example.invalid/demand ;;
  'aws --profile sandbox ecr get-login-password '*) echo fake ;;
  'git status '*) echo "${DIRTY:-}" ;;
  'git rev-parse HEAD') echo abc ;;
  'gh run view '*) echo "abc main ${RESULT:-success} push Verify demo" ;;
  'gh run download '*'-n demand-abc '*) exit 0 ;;
  'skopeo login '*) cat >/dev/null ;;
  'skopeo copy '*)
    [[ "$4" == --digestfile ]] || exit 98
    echo "$DIGEST" > "$5"
    exit "${PUSH_STATUS:-0}" ;;
  'helm upgrade '*) exit 0 ;;
  'kubectl config current-context') echo arn:aws:eks:us-east-1:123456789012:cluster/demo ;;
  'kubectl '*rollout*) exit 0 ;;
  'kubectl '*exec*) python3 -c 'import sys; compile(sys.stdin.read(), "smoke", "exec")' ;;
  *) exit 99 ;;
esac
MOCK
chmod +x "$tmp/mock"
for tool in aws git gh skopeo helm kubectl; do ln -s mock "$tmp/$tool"; done
export PATH="$tmp:$PATH"
if EXPECTED_ACCOUNT=000000000000 bash scripts/publish.sh; then exit 1; fi
if DIRTY=yes bash scripts/publish.sh; then exit 1; fi
if RESULT=failure bash scripts/publish.sh; then exit 1; fi
if grep -q '^skopeo'  "$LOG"; then exit 1; fi
if PUSH_STATUS=1 bash scripts/sandbox.sh; then exit 1; fi
if grep -q '^helm' "$LOG"; then exit 1; fi
output=$(bash scripts/publish.sh)
export IMAGE="example.invalid/demand@$DIGEST" EXPECTED_CONTEXT=arn:aws:eks:us-east-1:123456789012:cluster/demo
[[ "$output" == "$IMAGE" ]]
if EXPECTED_CONTEXT=wrong bash scripts/deploy.sh; then exit 1; fi
if IMAGE=latest bash scripts/deploy.sh; then exit 1; fi
if grep -q '^helm' "$LOG"; then exit 1; fi
bash scripts/sandbox.sh
grep -Fq "image=$IMAGE" "$LOG"
grep -q 'exec -i deployment/demand' "$LOG"
echo 'Simulated release passed, including expected rejection cases'
