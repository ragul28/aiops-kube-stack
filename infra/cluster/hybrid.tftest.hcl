mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-west-2a", "us-west-2b", "us-west-2c"] }
  }
}
variables {
  account       = "123456789012"
  operator_cidr = "192.0.2.1/32"
}
run "hybrid" {
  command = plan
  assert {
    condition     = aws_eks_node_group.secure["gpu"].capacity_type == "SPOT" && aws_eks_node_group.secure["gpu"].ami_type == "AL2023_x86_64_NVIDIA" && length(aws_eks_node_group.secure["gpu"].taint) == 1 && aws_eks_node_group.secure["cpu"].capacity_type == "ON_DEMAND"
    error_message = "Expected isolated NVIDIA Spot and On-Demand CPU pools."
  }
}
run "cpu_only" {
  command = plan
  variables { gpu = false }
  assert {
    condition     = (length(aws_eks_node_group.secure) == 1 && contains(keys(aws_eks_node_group.secure), "cpu"))
    error_message = "Disabling Spot must retain the CPU pool."
  }
}
run "reject_open_endpoint" {
  command = plan
  variables { operator_cidr = "0.0.0.0/0" }
  expect_failures = [var.operator_cidr]
}

run "sentinel_gpu" {
  command = plan
  variables { sentinel = true }
  assert {
    condition     = alltrue([for type in aws_eks_node_group.secure["gpu"].instance_types : startswith(type, "g6e.")]) && one(aws_launch_template.worker["gpu"].block_device_mappings).ebs[0].volume_size >= 120 && alltrue([for lt in aws_launch_template.worker : one(lt.block_device_mappings).ebs[0].encrypted])
    error_message = "Sentinel requires GPU memory for Nemotron and room for weights."
  }
  assert {
    condition     = aws_s3vectors_index.runbooks[0].dimension == 384 && aws_eks_pod_identity_association.sentinel[0].namespace == "sentinel"
    error_message = "Runbooks use the BGE embedding dimension and a scoped pod identity."
  }
  assert {
    condition = alltrue([
      for action in flatten([for s in jsondecode(aws_iam_role_policy.telemetry[0].policy).Statement : s.Action]) :
      can(regex("^(cloudwatch:Get|ec2:Describe|eks:Describe|dynamodb:Describe|cloudtrail:Lookup|s3:ListBucket|s3:GetEncryptionConfiguration|s3:GetBucketPublicAccessBlock|ecr:Describe)", action))
    ]) && contains(flatten([for s in jsondecode(aws_iam_role_policy.telemetry[0].policy).Statement : s.Action]), "cloudwatch:GetMetricData")
    error_message = "Live telemetry permissions must be strictly read-only."
  }
}
