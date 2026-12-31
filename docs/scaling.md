# SentinelOps scaling

Terraform installs Cluster Autoscaler and Metrics Server in `kube-system`. Apply the cluster root first so the EKS Pod Identity agent and the `cluster-autoscaler` service account association are available before Helm starts the autoscaler. It discovers EKS-managed Auto Scaling groups using their enabled and cluster ownership tags. Its IAM policy requires those same tags for capacity changes and instance removal. The control plane and autoscaler image both use Kubernetes 1.36. Review the autoscaler image pin whenever upgrading EKS. [Amazon EKS Cluster Autoscaler guidance](https://docs.aws.amazon.com/eks/latest/best-practices/cas.html)

The `cpu-secure` pool scales from one to three nodes, and `gpu-secure` scales from one to two subject to Spot capacity. Use Terraform to change those bounds. The autoscaler owns desired capacity within the bounds. Kubernetes retains two to six Sentinel API replicas targeting 70% of the `api` container's CPU request, and one to two Nemotron replicas targeting 30% (`600m` of the `2` CPU request) of the `vllm` container's CPU request. Because vLLM runs with CUDA Graphs (`PIECEWISE`) and `--async-scheduling`, host CPU idles near `17m` (`<1%`) and saturates near `770m–824m` (`38%–42%`) under heavy concurrent inference, making 30% the calibrated CPU proxy threshold for load-driven GPU scale-out. Nemotron averages utilization across its model containers and keeps its higher replica recommendation for at least ten minutes before scaling down. Each extra model replica needs a free GPU and must load its weights before serving traffic.

The GPU Auto Scaling group uses capacity rebalancing. EKS requests replacement Spot capacity when an instance is at risk. At the one-node minimum, inference can pause while a new worker joins and loads the model. The HPA uses CPU as a proxy and can miss workloads that saturate only the GPU.

## Verify a rollout

Run these checks against the intended EKS context after both Terraform roots and Flux finish reconciling.

```bash
kubectl -n kube-system rollout status deployment/cluster-autoscaler
kubectl -n kube-system rollout status deployment/metrics-server
kubectl get apiservice v1beta1.metrics.k8s.io
kubectl top pods -n sentinel
kubectl -n sentinel get hpa
kubectl -n kube-system get configmap cluster-autoscaler-status -o yaml
kubectl get nodes -L eks.amazonaws.com/nodegroup,workload
```

Confirm both HPAs have a measured CPU target and the status ConfigMap lists the secure Auto Scaling groups. In a reviewed test window, send enough representative requests to push the target container above its HPA CPU target (70% for the API, 30% for Nemotron). Watch the HPA increase replicas. When Kubernetes cannot place a replica, check its scheduling events and inspect the autoscaler logs for the corresponding pool's scale-up decision. For the model, verify that the second pod becomes ready after its node joins. Stop the test load and verify that the pod count returns to its minimum and surplus nodes are eventually removed. Pending GPU replicas may indicate insufficient Spot quota or capacity. [Amazon EKS Metrics Server guidance](https://docs.aws.amazon.com/eks/latest/userguide/metrics-server.html)

Metrics Server uses a Helm-generated certificate that the Kubernetes API aggregator verifies against the chart's CA bundle. Rotate the certificate before its one-year expiry by planning a chart upgrade with `tls.helm.lookup = false` for the rotation, then restoring the default lookup behavior. Verify the aggregated API and `kubectl top` after the upgrade.

## Roll back

Set `autoscaling_enabled=false` in the GitOps root and review its plan to remove Cluster Autoscaler. Apply the cluster root with the same setting to remove its dedicated IAM role and association. Existing node capacity can then be adjusted within the node group's configured bounds by the operator. Metrics Server continues supplying metrics to the HPAs. To roll back pod autoscaling as well, revert the HPA manifests through Git and restore the desired deployment replica counts in the same change.
