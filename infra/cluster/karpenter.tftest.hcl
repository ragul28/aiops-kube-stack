mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-west-2a", "us-west-2b", "us-west-2c"] }
  }
}

variables {
  account       = "123456789012"
  operator_cidr = "192.0.2.1/32"
}

run "karpenter_default" {
  command = plan

  variables { sentinel = true }

  override_resource {
    override_during = plan
    target          = aws_sqs_queue.karpenter_interruption[0]
    values = {
      arn = "arn:aws:sqs:us-west-2:123456789012:sentinelops-karpenter-interruption"
      id  = "https://sqs.us-west-2.amazonaws.com/123456789012/sentinelops-karpenter-interruption"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_iam_role.service["node"]
    values = {
      arn = "arn:aws:iam::123456789012:role/sentinelops-node-demo"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_iam_instance_profile.karpenter_node[0]
    values = {
      arn = "arn:aws:iam::123456789012:instance-profile/sentinelops-karpenter-node-demo"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_eks_cluster.main
    values = {
      arn = "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops"
    }
  }

  assert {
    condition = (
      aws_eks_pod_identity_association.karpenter[0].namespace == "kube-system" &&
      aws_eks_pod_identity_association.karpenter[0].service_account == "karpenter" &&
      length(aws_iam_role.autoscaler) == 0
    )
    error_message = "Karpenter must use Pod Identity for kube-system/karpenter and disable legacy Cluster Autoscaler."
  }

  assert {
    condition = (
      aws_sqs_queue.karpenter_interruption[0].sqs_managed_sse_enabled &&
      length(aws_cloudwatch_event_rule.karpenter_interruption) == 4 &&
      alltrue([for s in aws_subnet.nodes : s.tags["karpenter.sh/discovery"] == var.name])
    )
    error_message = "Karpenter requires encrypted interruption SQS, four EventBridge rules, and subnet discovery tags."
  }

  assert {
    condition = (
      aws_eks_node_group.secure["gpu"].scaling_config[0].min_size == 0 &&
      aws_eks_node_group.secure["cpu"].scaling_config[0].min_size == 1
    )
    error_message = "Karpenter mode keeps cpu-secure for system controllers while allowing gpu-secure to scale to zero."
  }

  assert {
    condition = !contains(
      flatten([for s in jsondecode(aws_iam_role_policy.karpenter[0].policy).Statement : s.Action]),
      "iam:CreateInstanceProfile"
    )
    error_message = "Karpenter controller must use the Terraform-owned instance profile without iam:CreateInstanceProfile."
  }
}

run "karpenter_disabled" {
  command = plan

  variables {
    sentinel            = true
    karpenter_enabled   = false
    autoscaling_enabled = false
  }

  assert {
    condition = (
      length(aws_iam_role.karpenter) == 0 &&
      length(aws_sqs_queue.karpenter_interruption) == 0 &&
      length(aws_iam_instance_profile.karpenter_node) == 0
    )
    error_message = "Disabling Karpenter must remove its IAM role, SQS queue, and instance profile."
  }
}
