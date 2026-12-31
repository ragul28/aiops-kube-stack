variable "autoscaling_enabled" {
  description = "Allow Sentinel's legacy Cluster Autoscaler to manage EKS node capacity (mutually exclusive with Karpenter)."
  type        = bool
  default     = false
}

resource "aws_iam_role" "autoscaler" {
  count       = var.sentinel && var.autoscaling_enabled && !var.karpenter_enabled ? 1 : 0
  name_prefix = "${substr(var.name, 0, 26)}-autoscaler-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = "kube-system"
          "aws:RequestTag/kubernetes-service-account" = "cluster-autoscaler"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "autoscaler" {
  count = length(aws_iam_role.autoscaler)
  name  = "scale-current-cluster"
  role  = aws_iam_role.autoscaler[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "autoscaling:DescribeAutoScalingGroups",
          "autoscaling:DescribeAutoScalingInstances",
          "autoscaling:DescribeLaunchConfigurations",
          "autoscaling:DescribeScalingActivities",
          "autoscaling:DescribeTags",
          "ec2:DescribeImages",
          "ec2:DescribeInstanceTypes",
          "ec2:DescribeLaunchTemplateVersions",
          "ec2:GetInstanceTypesFromInstanceRequirements"
        ]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.region } }
      },
      {
        Effect   = "Allow"
        Action   = ["eks:DescribeNodegroup"]
        Resource = "arn:aws:eks:${var.region}:${var.account}:nodegroup/${var.name}/*/*"
      },
      {
        Effect   = "Allow"
        Action   = ["autoscaling:SetDesiredCapacity", "autoscaling:TerminateInstanceInAutoScalingGroup"]
        Resource = "arn:aws:autoscaling:${var.region}:${var.account}:autoScalingGroup:*:autoScalingGroupName/*"
        Condition = {
          StringEquals = {
            "aws:ResourceTag/k8s.io/cluster-autoscaler/enabled"     = "true"
            "aws:ResourceTag/k8s.io/cluster-autoscaler/${var.name}" = "owned"
          }
        }
      }
    ]
  })
}

resource "aws_eks_pod_identity_association" "autoscaler" {
  count                = length(aws_iam_role.autoscaler)
  cluster_name         = aws_eks_cluster.main.name
  namespace            = "kube-system"
  service_account      = "cluster-autoscaler"
  role_arn             = aws_iam_role.autoscaler[0].arn
  disable_session_tags = false
  depends_on           = [aws_eks_addon.pod_identity, aws_iam_role_policy.autoscaler]
}
