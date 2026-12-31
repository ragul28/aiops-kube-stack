# Verification checklist

All implementation and deployment tasks are pending.

- [ ] Review supported questions, limits, data projection, cost and whether dynamic execution is justified.
- [ ] Add golden, boundary and extreme-value parity tests. Verify historical report rendering and zero sandbox launches for baseline requests.
- [ ] Test schema rejection, sensitive-field exclusion, malformed proposals, forged evidence and grounded summary validation.
- [ ] Pin runtime components and prove one-shot lifecycle, termination output and cleanup on a disposable fixture.
- [ ] Review Terraform plans for optional CPU resources, no GPU changes and no replacement of existing infrastructure.
- [ ] Build and scan the pinned runner through Actions. Validate Flux manifests, broker identity, admission controls and RBAC.
- [ ] Verify runtime identity, missing-runtime rejection, blocked network paths, absent credentials, filesystem isolation and resource limits.
- [ ] Exercise concurrency, cancellation, timeouts, stale leases, duplicate delivery, controller and broker restarts and orphan cleanup.
- [ ] Verify audit completeness and redaction using synthetic markers. Test reviewer access, UI failure states and archived history.
- [ ] Update API, architecture, deployment and rollback documentation. Run make check and make check-infra.
- [ ] After authorization, validate five simulations and both live CPU scenarios against archived evidence. Record timings and cost.
- [ ] Rehearse disabling the feature and confirm baseline availability and zero residual sandbox resources.
