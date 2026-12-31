# Implementation plan

## 1. Preserve the baseline

Extract a pure Python analyzer behind the existing analyze(series, threshold) interface in sentinel/tools.py. Retain finite-number validation, the 8,188-sample cap and strict comparison. Use a numerically stable mean and regression-test extreme finite inputs against the current Wasmtime implementation. Update sentinel/server.py, scripts/test-sentinel.py and UI step labels together. Read historical reports unchanged. Remove the WASM dependency only after parity and rollback checks.

## 2. Specify a narrow diagnostic interface

Add an optional diagnostic kind to the existing investigation request, disabled by default. Use the immutable input associated with the DynamoDB job in sentinel/jobs.py. Build a new allowlisted projection before prompting the model. Event classification runs in trusted code. Never pass through raw log messages. Missing samples break a consecutive window. Report sample counts unless timestamps justify a duration.

Nemotron returns a typed proposal containing kind, source and evidence IDs. The backend supplies the snapshot and all runtime settings. Reject unsupported kinds, imports outside the approved standard library subset, dynamic loading and oversized proposals. Static checks reduce mistakes. The runtime must contain the program even if these checks fail.

## 3. Prove the runtime before enabling it

Treat EKS compatibility as an open gate. Pin and test the Kubernetes Agent Sandbox controller, CRDs, runsc, containerd configuration, node image and CNI against the actual EKS version. Prove one-shot execution, no restart or reuse after completion, cleanup and network isolation on a disposable fixture. If controller lifecycle semantics prevent this, stop and review a one-shot Kubernetes Job design with the same gVisor controls. Never downgrade isolation.

Use Terraform for an optional dedicated encrypted, tainted CPU pool, runtime bootstrap and cluster-scoped prerequisites. Require a reviewed cost estimate and separate authorization before provisioning. Keep the existing GPU pool unchanged. Pin the runner image by digest through GitHub Actions and ECR. Terraform bootstraps Flux and platform policy. Flux owns static namespace resources, quotas, policies and broker deployment. Do not reconcile transient per-attempt resources through Git.

Require a verified RuntimeClass, restricted admission policy, non-root user, read-only root, dropped capabilities, no privilege escalation, compatible seccomp, bounded processes and ephemeral storage. Deny host namespaces, arbitrary volumes, service account tokens, pod identity and service links. Require enforced ingress and egress denial from startup plus independent node and metadata protections. Test them before allowing real input. Never assume a NetworkPolicy manifest alone proves isolation.

## 4. Separate orchestration from execution

The API authenticates to a dedicated broker using a scoped service identity. Only the broker may request the fixed sandbox template in a dedicated namespace. The API gets no new pod creation or exec permissions. Constrain the broker and controller with namespace RBAC and admission checks on the final pod. Reject overrides of image, command, runtime, mounts, identity or scheduling.

Use an immutable per-attempt input Secret mounted read-only, containing only the program and sanitized snapshot. Require encrypted storage, no request bodies in audit logs and short-lived owner-linked resources. A fixed launcher starts the interpreter with bounded streams, discards stderr and publishes one small JSON termination message. Treat the entire message and exit status as untrusted. The broker reads status through the Kubernetes API. No guest callback or network listener. Verify message size, truncation handling and single execution in the compatibility gate.

Bind attempts to investigation ID, attempt number and snapshot digest. Use deterministic resource names and conditional creation. Keep lease tokens private. Maintain the existing heartbeat and fence acceptance against the current lease. Reconcile existing attempts after restart, cancel stale ones and reject late output. Enforce concurrency with namespace quotas and broker backpressure. Use a broker deadline plus an independent orphan sweeper. Delete inputs, pods and controller objects even on cancellation.

## 5. Verify, audit and present

Recompute each supported result from trusted data. Reject invalid schema, inconsistent values or unknown evidence. Ground the report only in verified values and approved citations. Record investigation and attempt IDs, actor, input and source digests, runner digest, policy version, timing, status, reason code, verified output and cleanup outcome. Persist through the existing trusted storage path. Keep raw streams out of logs. Render diagnostic details as escaped text in the Next.js investigation timeline and history.

## 6. Release and rollback

Run local tests, CI, Terraform plan review and disposable isolation tests first. Enable simulations only, then the two read-only live CPU cases after review. Measure cold start, execution time, cleanup lag, failure rate and incremental CPU cost. Compare with implementing these two questions as ordinary trusted functions. Keep dynamic execution disabled if it adds no demonstrated diagnostic value.

Rollback by disabling dispatch, cancelling pending work, sweeping remaining objects and confirming baseline reports still complete. Revert the application digest through GitOps if needed. Remove optional infrastructure only through a separately reviewed Terraform plan after all workloads are gone. Preserve audit records and the existing cluster.
