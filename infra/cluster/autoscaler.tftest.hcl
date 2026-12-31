mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-west-2a", "us-west-2b", "us-west-2c"] }
  }
}

variables {
  account       = "123456789012"
  operator_cidr = "192.0.2.1/32"
}

run "sentinel_autoscaler" {
  command = plan

  variables {
    sentinel            = true
    karpenter_enabled   = false
    autoscaling_enabled = true
  }

  assert {
    condition = (
      aws_eks_pod_identity_association.autoscaler[0].namespace == "kube-system" &&
      aws_eks_pod_identity_association.autoscaler[0].service_account == "cluster-autoscaler"
    )
    error_message = "The autoscaler role must be associated with the Helm service account."
  }

  assert {
    condition = length([
      for statement in jsondecode(aws_iam_role_policy.autoscaler[0].policy).Statement :
      statement if try(
        toset(statement.Action) == toset(["autoscaling:SetDesiredCapacity", "autoscaling:TerminateInstanceInAutoScalingGroup"]) &&
        statement.Resource == "arn:aws:autoscaling:${var.region}:${var.account}:autoScalingGroup:*:autoScalingGroupName/*" &&
        statement.Condition.StringEquals["aws:ResourceTag/k8s.io/cluster-autoscaler/enabled"] == "true" &&
        statement.Condition.StringEquals["aws:ResourceTag/k8s.io/cluster-autoscaler/${var.name}"] == "owned",
        false
      )
    ]) == 1
    error_message = "Autoscaling writes must require both EKS discovery tags and stay in the current region and account."
  }
}

run "disabled_autoscaler" {
  command = plan

  variables {
    sentinel            = true
    autoscaling_enabled = false
  }

  assert {
    condition     = length(aws_iam_role.autoscaler) == 0 && length(aws_eks_pod_identity_association.autoscaler) == 0
    error_message = "Disabling autoscaling must also remove its IAM role and association."
  }
}
