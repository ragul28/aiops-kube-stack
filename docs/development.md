# Change workflow

Read [the constitution](../.specify/memory/constitution.md) and [agent instructions](../AGENTS.md). The current feature uses manually authored Spec Kit conventions. No CLI initialization has run.

1. Create a numbered feature directory in specs/. Describe user outcomes, failure cases and measurable acceptance criteria in spec.md.
2. Resolve assumptions with the owner. Record design choices, interfaces, data handling and rollback in plan.md.
3. Map each requirement to a test and implementation task in tasks.md. Review gaps before editing code.
4. Install sentinel/requirements.txt in a virtual environment. Run `make check check-infra` and update the [deployment guide](sentinelops.md).
5. Review GitHub Actions results. The SentinelOps workflow on main publishes the tested image to ECR and commits its digest for Flux. Verify the rollout and use the authenticated smoke test before marking tasks complete.
