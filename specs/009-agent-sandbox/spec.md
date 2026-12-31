# Isolated diagnostics for SentinelOps

Draft for review. This proposal changes the analysis stage of features 004–007. It grants no deployment or remediation authority.

## Operator outcome

An authenticated reviewer can ask why an incident occurred, see the measurements behind the answer and distinguish verified facts from model hypotheses. For example, two CPU spikes may share the same peak but differ in duration. The reviewer can request a sustained-breach analysis and inspect the exact sample window behind it.

## Execution contract

1. Every investigation keeps the existing peak, mean and count strictly above threshold. Move this fixed calculation to trusted Python after parity tests. Preserve report fields, validation and historical WASM traces. Ordinary analysis starts zero sandbox pods.
2. With the feature enabled, a reviewer can opt into extended diagnostics. Nemotron proposes one Python program for an approved question about a frozen snapshot. Initial questions cover longest consecutive breach and counts by approved log category. No public code submission endpoint, arbitrary shell, live resource access or package installation.
3. Supply only allowlisted numeric samples, relative times, threshold, categorical event codes and opaque evidence IDs. Exclude raw logs, prompts, credentials, resource names, personal identifiers and runbook text. Reject unknown fields and oversized or invalid input before scheduling. Isolation does not make sensitive inputs confidential.
4. Execute each attempt in a fresh, single-use Kubernetes sandbox with verified gVisor isolation. No shared workspace, credentials, network access, GPU or host mounts. Never execute generated code in the API, controller or an ordinary container, including during recovery.
5. Accept only bounded structured results with valid evidence references. Independently verify calculations against the frozen input. Never treat program output as instructions. Only verified observations may enter Nemotron's grounded report.
6. Show the question, execution status, duration, verified result, evidence and any failure reason in the console and archived report. Distinguish skipped, rejected, timed out, failed and verified. Preserve baseline analysis if extended diagnostics fail. Never report a failed diagnostic as successful.
7. Remediation remains advisory. A later write-capable workflow requires separate approval, authenticated operator identity, an exact action and target, expiry, audit and rollback. No approval button or infrastructure mutation in this release.

## Acceptance criteria

- All five simulations and both live CPU scenarios preserve baseline results, RAG citations, history and S3 evidence. Frozen inputs match the legacy peak and breach count exactly and mean within 1e-12 absolute or relative tolerance.
- For samples [40, 85, 95, 80, 91] at threshold 80, return three breaches and a longest run of two at zero-based indices 1–2. A fixture with two timeout events and one retry returns both correct counts. Reject forged counts, unknown IDs, extra fields and non-finite values.
- Proposed limits per attempt are 8 KiB source, 64 KiB snapshot, 2 KiB result, 500 millicores, 256 MiB guest container memory, 32 MiB writable scratch and 15 seconds of execution. Allow 120 seconds end to end and at most two concurrent sandboxes cluster-wide. Measure runtime overhead separately.
- Prove isolation on the target runtime with controlled canaries. Zero successful connections to external, cluster, DNS, node or metadata endpoints. No readable projected credentials or prior-run markers. Missing runtime or policy enforcement blocks dispatch.
- Verify normal completion, invalid output, resource exhaustion, cancellation, lease loss and broker restart. No stale result can update a report. Delete sandbox resources and inputs within 120 seconds of termination or deadline. Alert and stop dispatch on cleanup failure.
- Each attempt has a searchable audit record. No generated source, raw snapshot, unvalidated output or secrets appear in application logs, UI traces or durable diagnostic records.
