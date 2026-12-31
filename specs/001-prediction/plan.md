# Implementation plan
Fit a line in Python using least squares. Split synthetic observations by index before fitting. Hash the canonical model JSON for identification. Exercise the HTTP boundary with a loopback client. Build a non-root image and release via Helm. Run checks on pushes and pull requests.

Use an existing AWS Kubernetes cluster and private ECR repository to keep provisioning independent of the demo. Verify account before publication and context before rollout. Pass the digest from ECR to Helm and test the service from the pod. Retain previous images for rollback. See [operations](../../docs/operations.md).
