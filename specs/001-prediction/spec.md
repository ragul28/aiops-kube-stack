# Equipment demand demo
As an operator I want to reproduce a model from synthetic hourly workload data and check predictions locally before deploying to AWS Kubernetes.

- R1. Training on requests per second must yield the same artifact twice and score under 2 workers mean absolute error on held-out samples.
- R2. POST /predict with 100 requests per second returns 7 workers and the model ID. Reject malformed, negative, nonfinite and out-of-range inputs.
- R3. Package the tested model with its server. Expose health and prediction only through a cluster service by default.
- R4. Provide a repeatable AWS deployment path, smoke check, rollback and cleanup. Keep live cloud operations manual.

This educational model cannot drive real autoscaling. Production traffic, HA and real customer data are outside the demo.
