variable "karpenter_enabled" {
  description = "Provision Karpenter IAM, SQS Spot interruption queue, EventBridge rules, and discovery tags."
  type        = bool
  default     = true
}

locals {
  karpenter_active = var.sentinel && var.karpenter_enabled
  karpenter_events = local.karpenter_active ? {
    spot_interruption = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Spot Instance Interruption Warning"]
    }
    rebalance = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Instance Rebalance Recommendation"]
    }
    instance_state = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Instance State-change Notification"]
    }
    scheduled_change = {
      source      = ["aws.health"]
      detail-type = ["AWS Health Event"]
    }
  } : {}
}

resource "aws_ec2_tag" "karpenter_cluster_sg" {
  count       = local.karpenter_active ? 1 : 0
  resource_id = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  key         = "karpenter.sh/discovery"
  value       = var.name
}

resource "aws_iam_instance_profile" "karpenter_node" {
  count       = local.karpenter_active ? 1 : 0
  name_prefix = "${substr(var.name, 0, 26)}-karpenter-node-"
  role        = aws_iam_role.service["node"].name
}

resource "aws_sqs_queue" "karpenter_interruption" {
  count                     = local.karpenter_active ? 1 : 0
  name                      = "${var.name}-karpenter-interruption"
  message_retention_seconds = 300
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue_policy" "karpenter_interruption" {
  count     = local.karpenter_active ? 1 : 0
  queue_url = aws_sqs_queue.karpenter_interruption[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowEventBridgeAndSQS"
        Effect    = "Allow"
        Principal = { Service = ["events.amazonaws.com", "sqs.amazonaws.com"] }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.karpenter_interruption[0].arn
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = var.account
          }
        }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sqs:*"
        Resource  = aws_sqs_queue.karpenter_interruption[0].arn
        Condition = {
          Bool = { "aws:SecureTransport" = "false" }
        }
      }
    ]
  })
}

resource "aws_cloudwatch_event_rule" "karpenter_interruption" {
  for_each      = local.karpenter_events
  name          = "${var.name}-karpenter-${replace(each.key, "_", "-")}"
  event_pattern = jsonencode(each.value)
}

resource "aws_cloudwatch_event_target" "karpenter_interruption" {
  for_each  = aws_cloudwatch_event_rule.karpenter_interruption
  rule      = each.value.name
  target_id = "KarpenterInterruptionQueue"
  arn       = aws_sqs_queue.karpenter_interruption[0].arn
}

resource "aws_iam_role" "karpenter" {
  count       = local.karpenter_active ? 1 : 0
  name_prefix = "${substr(var.name, 0, 26)}-karpenter-"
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
          "aws:RequestTag/kubernetes-service-account" = "karpenter"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "karpenter" {
  count = length(aws_iam_role.karpenter)
  name  = "karpenter-controller"
  role  = aws_iam_role.karpenter[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowScopedEC2InstanceAccessActions"
        Effect = "Allow"
        Action = ["ec2:RunInstances", "ec2:CreateFleet"]
        Resource = [
          "arn:aws:ec2:${var.region}::image/*",
          "arn:aws:ec2:${var.region}::snapshot/*",
          "arn:aws:ec2:${var.region}:*:security-group/*",
          "arn:aws:ec2:${var.region}:*:subnet/*",
          "arn:aws:ec2:${var.region}:*:capacity-reservation/*"
        ]
      },
      {
        Sid    = "AllowScopedEC2LaunchTemplateAccessActions"
        Effect = "Allow"
        Action = ["ec2:RunInstances", "ec2:CreateFleet"]
        Resource = [
          "arn:aws:ec2:${var.region}:${var.account}:launch-template/*"
        ]
        Condition = {
          StringEquals = { "aws:ResourceTag/kubernetes.io/cluster/${var.name}" = "owned" }
          StringLike   = { "aws:ResourceTag/karpenter.sh/nodepool" = "*" }
        }
      },
      {
        Sid    = "AllowScopedEC2InstanceActionsWithTags"
        Effect = "Allow"
        Action = ["ec2:RunInstances", "ec2:CreateFleet", "ec2:CreateLaunchTemplate"]
        Resource = [
          "arn:aws:ec2:${var.region}:${var.account}:fleet/*",
          "arn:aws:ec2:${var.region}:${var.account}:instance/*",
          "arn:aws:ec2:${var.region}:${var.account}:volume/*",
          "arn:aws:ec2:${var.region}:${var.account}:network-interface/*",
          "arn:aws:ec2:${var.region}:${var.account}:launch-template/*",
          "arn:aws:ec2:${var.region}:${var.account}:spot-instances-request/*"
        ]
        Condition = {
          StringEquals = {
            "aws:RequestTag/kubernetes.io/cluster/${var.name}" = "owned"
            "aws:RequestTag/eks:eks-cluster-name"              = var.name
          }
          StringLike = {
            "aws:RequestTag/karpenter.sh/nodepool" = "*"
          }
        }
      },
      {
        Sid    = "AllowScopedResourceCreationTagging"
        Effect = "Allow"
        Action = ["ec2:CreateTags"]
        Resource = [
          "arn:aws:ec2:${var.region}:${var.account}:fleet/*",
          "arn:aws:ec2:${var.region}:${var.account}:instance/*",
          "arn:aws:ec2:${var.region}:${var.account}:volume/*",
          "arn:aws:ec2:${var.region}:${var.account}:network-interface/*",
          "arn:aws:ec2:${var.region}:${var.account}:launch-template/*",
          "arn:aws:ec2:${var.region}:${var.account}:spot-instances-request/*"
        ]
        Condition = {
          StringEquals = {
            "aws:RequestTag/kubernetes.io/cluster/${var.name}" = "owned"
            "aws:RequestTag/eks:eks-cluster-name"              = var.name
            "ec2:CreateAction"                                 = ["RunInstances", "CreateFleet", "CreateLaunchTemplate"]
          }
          StringLike = {
            "aws:RequestTag/karpenter.sh/nodepool" = "*"
          }
        }
      },
      {
        Sid      = "AllowScopedResourceTagging"
        Effect   = "Allow"
        Action   = ["ec2:CreateTags"]
        Resource = "arn:aws:ec2:${var.region}:${var.account}:instance/*"
        Condition = {
          StringEquals = { "aws:ResourceTag/kubernetes.io/cluster/${var.name}" = "owned" }
          StringLike   = { "aws:ResourceTag/karpenter.sh/nodepool" = "*" }
          "ForAllValues:StringEquals" = {
            "aws:TagKeys" = ["eks:eks-cluster-name", "karpenter.sh/nodeclaim", "Name"]
          }
        }
      },
      {
        Sid    = "AllowScopedDeletion"
        Effect = "Allow"
        Action = ["ec2:TerminateInstances", "ec2:DeleteLaunchTemplate"]
        Resource = [
          "arn:aws:ec2:${var.region}:${var.account}:instance/*",
          "arn:aws:ec2:${var.region}:${var.account}:launch-template/*"
        ]
        Condition = {
          StringEquals = { "aws:ResourceTag/kubernetes.io/cluster/${var.name}" = "owned" }
          StringLike   = { "aws:ResourceTag/karpenter.sh/nodepool" = "*" }
        }
      },
      {
        Sid    = "AllowRegionalReadActions"
        Effect = "Allow"
        Action = [
          "ec2:DescribeAvailabilityZones",
          "ec2:DescribeCapacityReservations",
          "ec2:DescribeImages",
          "ec2:DescribeInstances",
          "ec2:DescribeInstanceTypeOfferings",
          "ec2:DescribeInstanceTypes",
          "ec2:DescribeLaunchTemplates",
          "ec2:DescribeSecurityGroups",
          "ec2:DescribeSpotPriceHistory",
          "ec2:DescribeSubnets"
        ]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.region } }
      },
      {
        Sid      = "AllowSSMReadActions"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${var.region}::parameter/aws/service/*"
      },
      {
        Sid      = "AllowPricingReadActions"
        Effect   = "Allow"
        Action   = ["pricing:GetProducts"]
        Resource = "*"
      },
      {
        Sid      = "AllowInterruptionQueueActions"
        Effect   = "Allow"
        Action   = ["sqs:DeleteMessage", "sqs:GetQueueUrl", "sqs:ReceiveMessage"]
        Resource = aws_sqs_queue.karpenter_interruption[0].arn
      },
      {
        Sid      = "AllowPassingInstanceRole"
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = aws_iam_role.service["node"].arn
        Condition = {
          StringEquals = { "iam:PassedToService" = "ec2.amazonaws.com" }
        }
      },
      {
        Sid      = "AllowInstanceProfileRead"
        Effect   = "Allow"
        Action   = ["iam:GetInstanceProfile"]
        Resource = aws_iam_instance_profile.karpenter_node[0].arn
      },
      {
        Sid      = "AllowScopedInstanceProfileList"
        Effect   = "Allow"
        Action   = ["iam:ListInstanceProfiles"]
        Resource = "arn:aws:iam::${var.account}:instance-profile/karpenter/${var.region}/${var.name}/*"
      },
      {
        Sid      = "AllowAPIServerEndpointDiscovery"
        Effect   = "Allow"
        Action   = ["eks:DescribeCluster"]
        Resource = aws_eks_cluster.main.arn
      }
    ]
  })
}

resource "aws_eks_pod_identity_association" "karpenter" {
  count                = length(aws_iam_role.karpenter)
  cluster_name         = aws_eks_cluster.main.name
  namespace            = "kube-system"
  service_account      = "karpenter"
  role_arn             = aws_iam_role.karpenter[0].arn
  disable_session_tags = false
  depends_on           = [aws_eks_addon.pod_identity, aws_iam_role_policy.karpenter]
}

output "karpenter_interruption_queue" {
  value = one(aws_sqs_queue.karpenter_interruption[*].name)
}

output "karpenter_instance_profile" {
  value = one(aws_iam_instance_profile.karpenter_node[*].name)
}
