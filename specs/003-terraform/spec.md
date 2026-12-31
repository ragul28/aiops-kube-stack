# Reproducible hybrid sandbox

R7. From an empty sandbox with credentials and quota, create an isolated network, ECR and EKS with one On-Demand CPU node and zero or one GPU Spot node. Restrict public Kubernetes access to the operator. Allow CPU testing during Spot shortages.

R8. Install the tested digest and NVIDIA device plugin through Terraform. Verify 100 requests per second predicts 7 workers and run a GPU job separately. Destroy releases before infrastructure. Keep state and cloud identifiers private.
