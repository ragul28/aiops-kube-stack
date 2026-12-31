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
run "sync" {
  command = plan
  assert {
    condition     = helm_release.sync.namespace == "flux-system" && yamldecode(helm_release.sync.values[0]).settings.vector_index == "runbooks"
    error_message = "Expected Flux to reconcile the configured runbooks."
  }
}
run "wrong_account" {
  command = plan
  variables { context = "arn:aws:eks:us-west-2:000000000000:cluster/sentinelops" }
  expect_failures = [helm_release.sync]
}
