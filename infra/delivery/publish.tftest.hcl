mock_provider "aws" {
  mock_data "aws_ecr_repository" {
    defaults = { arn = "arn:aws:ecr:us-west-2:123456789012:repository/sentinelops" }
  }
}
variables {
  subject_prefix    = "repo:ragul28@1/aiops-kube-stack@2"
  account           = "123456789012"
  region            = "us-west-2"
  name              = "sentinelops"
  existing_provider = true
}
run "publisher" {
  command = plan
  assert {
    condition     = jsondecode(aws_iam_role.publish.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:ragul28@1/aiops-kube-stack@2:ref:refs/heads/main"
    error_message = "Only the main branch can assume this role."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.publish.policy).Statement[1].Resource == "arn:aws:ecr:us-west-2:123456789012:repository/sentinelops"
    error_message = "Image publication must be scoped to the project registry path."
  }
}
run "wildcard" {
  command = plan
  variables { repository = "ragul28/*" }
  expect_failures = [var.repository]
}
