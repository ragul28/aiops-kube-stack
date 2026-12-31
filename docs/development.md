# Change workflow

Read [the constitution](../.specify/memory/constitution.md) and [agent instructions](../AGENTS.md). The current feature uses manually authored Spec Kit conventions. No CLI initialization has run.

1. Create a numbered feature directory in specs/. Describe user outcomes, failure cases and measurable acceptance criteria in spec.md.
2. Resolve assumptions with the owner. Record design choices, interfaces, data handling and rollback in plan.md.
3. Map each requirement to a test and implementation task in tasks.md. Review gaps before editing code.
4. Run make check and make image. The HTTP test uses a socket pair and bypasses TCP binding. The GitHub Actions workflow adds a real TCP check against Docker when pushed.
5. Update the walkthrough and operations guide. Include actual test results and outstanding risks in the pull request. Mark tasks complete only after verification.

The workflow only builds and tests. It has read-only repository access and does not publish images or deploy. Review dependency versions and pin image digests and action revisions before using this for production.

The release tests in make check simulate gh, Git, AWS, Skopeo, Helm and kubectl. Expected rejections include a dirty checkout, failed run, wrong account, wrong context and malformed digest. A failed push must stop deployment. Real Helm lint and template checks run separately. CI uses a temporary kind cluster and exports the tested image only for main pushes and manual main runs. See [sandbox deployment](operations.md#build-in-github-actions-and-deploy-to-sandbox).

CI retries health checks once per second during startup because Docker and port forwarding can reset connections before the service is ready. Prediction checks run once after readiness.
