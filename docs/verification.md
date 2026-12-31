# Oregon sandbox verification

On 31 December 2026 the [image build](https://github.com/ragul28/aiops-kube-stack/actions/runs/52919408851) at `ea99535` passed Docker and kind tests. The downloaded archive matched the Actions checksum. ECR and the running pod reported digest `sha256:b2a01346154ddc6f1ff7047e391c15cf54e81f4e99e190c9b8e25c1a5d73cca4`. The [Terraform change](https://github.com/ragul28/aiops-kube-stack/actions/runs/52921031628) passed both Actions jobs. It left the Docker build inputs and application chart unchanged.

| Check | Observed result |
| --- | --- |
| AWS plan | 22 additions and no changes or deletions |
| EKS 1.36 | On-Demand t3.medium and Spot g4dn.xlarge ready in separate zones |
| Terraform releases | API and NVIDIA plugin installed, subsequent plan showed no drift |
| Service DNS | 100 requests per second returned 7 workers and model 164e65e703a5d114 |
| Spot GPU | CUDA vector addition passed for 50,000 elements |
| Loss of GPU capacity | After scaling Spot to zero, the GPU node became unavailable. The CPU pod stayed ready with zero restarts and repeated the same prediction. |
| Release teardown | Terraform destroyed both Helm releases. The test image and repository were deleted. |

The live test used eksctl and CloudFormation for the temporary cluster and AWS CLI for the repository. Terraform managed the two Helm releases. The AWS Terraform root was validated and planned against AWS. Its complete apply and destroy cycle remains untested.

The CUDA job finished before eksctl installed an additional NVIDIA plugin automatically. That duplicate later restarted during scale-down. Use one plugin owner. If testing with eksctl and the releases root, pass `--install-nvidia-plugin=false`. The [Terraform procedure](terraform.md) does not invoke eksctl.

The CPU model does not use CUDA. The GPU test verifies scheduling and computation. Scaling the node group down tests loss of capacity, without simulating an AWS interruption notice.
