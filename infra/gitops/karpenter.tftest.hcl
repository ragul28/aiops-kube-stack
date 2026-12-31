mock_provider "helm" {}

variables {
  context                      = "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops"
  kubeconfig                   = "/tmp/example"
  karpenter_interruption_queue = "sentinelops-karpenter-interruption"
  karpenter_instance_profile   = "sentinelops-karpenter-node-demo"
  settings = {
    registry      = "123456789012.dkr.ecr.us-west-2.amazonaws.com/sentinelops"
    region        = "us-west-2"
    vector_bucket = "demo-vectors"
    vector_index  = "runbooks"
    report_bucket = "demo-reports"
    model_bucket  = "demo-models"
    table         = "investigations"
  }
}

run "karpenter_releases" {
  command = plan

  assert {
    condition = (
      length(helm_release.karpenter) == 1 &&
      length(helm_release.karpenter_pools) == 1 &&
      length(helm_release.autoscaler) == 0 &&
      yamldecode(helm_release.karpenter[0].values[0]).settings.clusterName == "sentinelops" &&
      yamldecode(helm_release.karpenter[0].values[0]).settings.interruptionQueue == "sentinelops-karpenter-interruption" &&
      yamldecode(helm_release.karpenter[0].values[0]).serviceAccount.name == "karpenter" &&
      yamldecode(helm_release.nvidia.values[0]).nodeSelector.workload == "gpu"
    )
    error_message = "Karpenter must run with cluster interruption queue, scoped service account, pools chart, and workload=gpu NVIDIA plugin selector."
  }
}
