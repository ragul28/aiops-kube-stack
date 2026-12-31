mock_provider "helm" {}

variables {
  context    = "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops"
  kubeconfig = "/tmp/example"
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

run "scaling_releases" {
  command = plan

  variables {
    karpenter_enabled   = false
    autoscaling_enabled = true
  }

  assert {
    condition = (
      yamldecode(helm_release.autoscaler[0].values[0]).autoDiscovery.clusterName == "sentinelops" &&
      yamldecode(helm_release.autoscaler[0].values[0]).awsRegion == "us-west-2" &&
      yamldecode(helm_release.autoscaler[0].values[0]).rbac.serviceAccount.name == "cluster-autoscaler" &&
      startswith(yamldecode(helm_release.autoscaler[0].values[0]).image.tag, "v1.36.")
    )
    error_message = "Use the cluster's discovery scope, the IAM-associated service account and the EKS 1.36 image."
  }

  assert {
    condition = (
      yamldecode(helm_release.metrics_server.values[0]).tls.type == "helm" &&
      !yamldecode(helm_release.metrics_server.values[0]).apiService.insecureSkipTLSVerify
    )
    error_message = "The Metrics Server APIService must verify the server certificate."
  }
}

run "pod_scaling_only" {
  command = plan

  variables {
    karpenter_enabled   = false
    autoscaling_enabled = false
  }

  assert {
    condition     = length(helm_release.autoscaler) == 0 && helm_release.metrics_server.name == "metrics-server"
    error_message = "Disabling node autoscaling must retain metrics for the workload HPAs."
  }
}
