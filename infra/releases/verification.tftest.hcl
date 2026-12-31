mock_provider "helm" {}
variables {
  context    = "arn:aws:eks:us-west-2:123456789012:cluster/demand-sandbox"
  kubeconfig = "/tmp/example"
  image      = "123456789012.dkr.ecr.us-west-2.amazonaws.com/demand-sandbox@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}
run "both_releases" {
  command = plan
  assert {
    condition     = length(helm_release.nvidia) == 1 && yamldecode(helm_release.demand.values[0]).image == var.image
    error_message = "Install the plugin and deploy the exact digest."
  }
}
run "cpu_only" {
  command = plan
  variables { gpu = false }
  assert {
    condition     = length(helm_release.nvidia) == 0
    error_message = "CPU only runs must omit the NVIDIA plugin."
  }
}
run "reject_tag" {
  command = plan
  variables { image = "example:latest" }
  expect_failures = [var.image]
}
run "reject_wrong_region" {
  command = plan
  variables { context = "arn:aws:eks:us-east-2:123456789012:cluster/demand-sandbox" }
  expect_failures = [helm_release.demand]
}
