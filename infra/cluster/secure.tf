resource "aws_launch_template" "worker" {
  for_each    = var.sentinel ? (var.gpu ? toset(["cpu", "gpu"]) : toset(["cpu"])) : toset([])
  name_prefix = "${var.name}-${each.key}-"
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    http_endpoint               = "enabled"
  }
  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      encrypted             = true
      volume_type           = "gp3"
      volume_size           = each.key == "gpu" ? 160 : 40
      delete_on_termination = true
    }
  }
}

resource "aws_eks_node_group" "secure" {
  for_each        = aws_launch_template.worker
  cluster_name    = aws_eks_cluster.main.name
  node_group_name = "${each.key}-secure"
  node_role_arn   = aws_iam_role.service["node"].arn
  subnet_ids      = aws_subnet.nodes[*].id
  labels          = { workload = each.key }
  capacity_type   = each.key == "gpu" ? "SPOT" : "ON_DEMAND"
  instance_types  = each.key == "gpu" ? ["g6e.xlarge"] : ["t3.large"]
  ami_type        = each.key == "gpu" ? "AL2023_x86_64_NVIDIA" : "AL2023_x86_64_STANDARD"
  launch_template {
    id      = each.value.id
    version = each.value.latest_version
  }
  scaling_config {
    min_size     = each.key == "gpu" ? (var.karpenter_enabled ? 0 : 1) : 1
    desired_size = 1
    max_size     = each.key == "gpu" ? (var.karpenter_enabled ? 1 : 2) : (var.karpenter_enabled ? 2 : 3)
  }
  dynamic "taint" {
    for_each = each.key == "gpu" ? [1] : []
    content {
      key    = "nvidia.com/gpu"
      value  = "true"
      effect = "NO_SCHEDULE"
    }
  }
  lifecycle { ignore_changes = [scaling_config[0].desired_size] }
  depends_on = [aws_eks_addon.network]
}
