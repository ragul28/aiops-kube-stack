# Operate a Helm release

Use a dedicated test cluster. Check the current context and AWS account before changing anything. The target nodes must be able to pull the image or already have it imported. The default localhost tag is for local imports only.

```sh
kubectl config current-context
helm upgrade --install demand ./chart -n demo --create-namespace --set-string image="${IMAGE:?set a node-accessible image reference}" --wait --timeout 5m
kubectl -n demo get pods,svc
kubectl -n demo port-forward svc/demand 8080:80
```

Repeat the [example requests](start.md) while forwarding. Stop forwarding with Ctrl+C. Record the model ID and image digest with each release. Use a new immutable image reference for each change.

If the pod is pending, inspect `kubectl -n demo describe pods` for resource or image pull errors. For restart loops check `kubectl -n demo logs deployment/demand --previous`. A missing model means the build did not produce the expected artifact. Rebuild from the supplied Dockerfile. For an empty service check readiness and labels with `kubectl -n demo get endpointslices,pods --show-labels`.

Use `helm history demand -n demo` to choose a known good revision. Run `helm rollback demand REVISION -n demo --wait` with that number and repeat the smoke test. If this was the first install, remove it with `helm uninstall demand -n demo`. This leaves the namespace and cloud infrastructure intact.

## Build in GitHub Actions and deploy to sandbox

Use a clean checkout of the main commit, GitHub CLI with Actions read and workflow dispatch access, AWS CLI with a sandbox profile, Skopeo, Helm and kubectl. No local Docker daemon is required. The existing EKS cluster needs amd64 nodes, DNS and permission to pull from the existing private ECR repository. The sandbox identity needs EKS DescribeCluster, Kubernetes access and ECR login, describe and push permissions. Publishing incurs storage charges.

After pushing the workflow to main, use the push run or dispatch a new one. Replace all example values with the intended targets.

```sh
export GH_REPO=ragul28/aiops-kube-stack
gh auth status
gh workflow run check.yml -R "$GH_REPO" --ref main
gh run list -R "$GH_REPO" --workflow check.yml --branch main --limit 5
export RUN_ID=123456789
gh run watch "$RUN_ID" -R "$GH_REPO" --exit-status
aws --profile sandbox sts get-caller-identity
export AWS_REGION=us-east-1 EXPECTED_ACCOUNT=123456789012
export REPOSITORY=demand EKS_CLUSTER=demo
bash scripts/sandbox.sh
```

The runner tests in Docker and kind before uploading the image for three days. The script creates a temporary EKS configuration, checks the account and commit, downloads the matching artifact with gh and copies it to ECR with Skopeo. It deploys by digest and deletes temporary credentials on exit. No AWS keys go to GitHub. To inspect a release later, recreate the sandbox kubeconfig in a temporary directory and verify its context before running the commands above.

For other Kubernetes distributions, configure the intended context and registry access separately. Run `IMAGE=$(bash scripts/publish.sh) && export IMAGE` to publish only. Proceed below only on success.

After uninstall, delete only demo images no longer needed for rollback using their exact digest in ECR. Do not delete a shared repository. Removing an image or release does not stop cluster charges.

## Automated rollout after publishing

For an existing Kubernetes cluster with DNS and ECR pull access, use this instead of the manual Helm install. Review the context name independently before setting it. The script requires deployment, service, namespace, Helm release secret and pod exec permissions.

```sh
export EXPECTED_CONTEXT='replace-with-your-demo-context'
bash scripts/deploy.sh
```

The script rejects a different active context or an image without a SHA-256 digest. It installs the chart, waits for rollout and runs a Python client inside the pod against the service DNS name. Expect 7 workers and the same ID as the health endpoint. On failure the release stays available for inspection. Follow the rollback procedure above. A DNS error can indicate missing cluster DNS. If pod exec is restricted, use the manual port-forward check.

No infrastructure is provisioned by these scripts. The demo assumes an existing cluster and ECR repository. CI uses an ephemeral kind cluster with a locally imported image, so it cannot validate AWS permissions.

## Compare sandbox regions before deployment

Run this read-only inventory before choosing AWS_REGION. The discovery endpoint is only a starting point. The command can take a long time because it requests both default and applied quotas for every service listed by Service Quotas across enabled regions. It needs EC2 DescribeRegions, EKS ListClusters, ECR DescribeRepositories and Service Quotas list permissions.

```sh
umask 077
python3 scripts/regions.py --cluster "$EKS_CLUSTER" --repository "$REPOSITORY" > sandbox-regions.jsonl
```

Each JSON line covers one region. Exit code 2 means partial results. Check errors before treating a missing resource as absent. Prefer the region containing both intended resources. If multiple match, compare available node CPU and memory, subnet addresses, latency to clients and cost. Check actual usage separately using the reported CloudWatch metric where available or the service console. Applied limits alone cannot establish headroom. Global limits may repeat. Resource-specific limits and quotas outside Service Quotas require separate checks. If no region matches, confirm the infrastructure plan before creating resources.

For a new environment, follow the [Terraform deployment guide](terraform.md). The existing-cluster scripts accept DEPLOY_PROFILE and default to sandbox.
