# SentinelOps on EKS

The private console presents five synthetic incidents. Select a scenario, inspect the threshold and timeline, and choose **Run AI Investigation**. The API embeds the evidence, queries S3 Vectors and asks Nemotron to call the analysis tool. A WebAssembly instance computes peak, mean and breaches with no host imports. The server validates the model response against supplied evidence and runbook identifiers. DynamoDB retains progress and S3 stores the completed evidence record.

Use `bash scripts/review.sh` with the deployment profile and state directory to open the private port forward. Open [the console](http://127.0.0.1:8787/) while it runs. The API exposes liveness at /live and combined model and index readiness at /health. Keep this unauthenticated sandbox on loopback.
