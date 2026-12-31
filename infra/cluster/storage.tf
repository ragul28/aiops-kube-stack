resource "aws_s3vectors_vector_bucket" "sentinel" {
  count              = var.sentinel ? 1 : 0
  region             = var.region
  vector_bucket_name = "${var.name}-${var.account}-vectors"
  force_destroy      = true
}

resource "aws_s3vectors_index" "runbooks" {
  count              = var.sentinel ? 1 : 0
  vector_bucket_name = aws_s3vectors_vector_bucket.sentinel[count.index].vector_bucket_name
  index_name         = "runbooks"
  data_type          = "float32"
  dimension          = 384
  distance_metric    = "cosine"
}

resource "aws_s3_bucket" "reports" {
  count         = var.sentinel ? 1 : 0
  region        = var.region
  bucket        = "${var.name}-${var.account}-reports"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "reports" {
  count                   = var.sentinel ? 1 : 0
  bucket                  = aws_s3_bucket.reports[count.index].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "reports" {
  count  = var.sentinel ? 1 : 0
  bucket = aws_s3_bucket.reports[count.index].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket" "models" {
  count         = var.sentinel ? 1 : 0
  region        = var.region
  bucket        = "${var.name}-${var.account}-models"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "models" {
  count                   = var.sentinel ? 1 : 0
  bucket                  = aws_s3_bucket.models[count.index].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "models" {
  count  = var.sentinel ? 1 : 0
  bucket = aws_s3_bucket.models[count.index].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_dynamodb_table" "investigations" {
  count        = var.sentinel ? 1 : 0
  name         = "${var.name}-investigations"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"
  point_in_time_recovery { enabled = true }
  dynamic "attribute" {
    for_each = toset(["history_partition", "history_order", "queue_partition", "available_at"])
    content {
      name = attribute.value
      type = attribute.value == "available_at" ? "N" : "S"
    }
  }
  global_secondary_index {
    name               = "investigation-history"
    hash_key           = "history_partition"
    range_key          = "history_order"
    projection_type    = "INCLUDE"
    non_key_attributes = ["report"]
  }
  global_secondary_index {
    name            = "investigation-queue"
    hash_key        = "queue_partition"
    range_key       = "available_at"
    projection_type = "KEYS_ONLY"
  }

  attribute {
    name = "id"
    type = "S"
  }
}

resource "aws_eks_addon" "pod_identity" {
  count        = var.sentinel ? 1 : 0
  cluster_name = aws_eks_cluster.main.name
  addon_name   = "eks-pod-identity-agent"
  depends_on   = [aws_eks_node_group.secure]
}

resource "aws_iam_role" "sentinel" {
  count       = var.sentinel ? 1 : 0
  name_prefix = "${substr(var.name, 0, 28)}-sentinel-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = "sentinel"
          "aws:RequestTag/kubernetes-service-account" = "sentinel"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "sentinel" {
  count = var.sentinel ? 1 : 0
  name  = "sentinel-storage"
  role  = aws_iam_role.sentinel[count.index].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3vectors:PutVectors", "s3vectors:QueryVectors", "s3vectors:GetVectors"]
        Resource = aws_s3vectors_index.runbooks[count.index].index_arn
      },
      {
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.reports[count.index].arn}/reports/*"
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:UpdateItem"]
        Resource = aws_dynamodb_table.investigations[count.index].arn
      },
      {
        Effect   = "Allow"
        Action   = "dynamodb:Query"
        Resource = "${aws_dynamodb_table.investigations[count.index].arn}/index/investigation-*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "telemetry" {
  count = var.sentinel ? 1 : 0
  name  = "sentinel-telemetry-readonly"
  role  = aws_iam_role.sentinel[count.index].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "cloudwatch:GetMetricData",
          "ec2:DescribeInstances",
          "ec2:DescribeVolumes",
          "ec2:DescribeSecurityGroups",
          "ec2:DescribeSubnets",
          "ec2:DescribeVpcs",
          "ec2:DescribeSpotPriceHistory",
          "cloudtrail:LookupEvents"
        ]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = ["eks:DescribeCluster", "eks:DescribeNodegroup"]
        Resource = [
          "arn:aws:eks:${var.region}:${var.account}:cluster/${var.name}",
          "arn:aws:eks:${var.region}:${var.account}:nodegroup/${var.name}/*/*"
        ]
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:DescribeTable"]
        Resource = "arn:aws:dynamodb:${var.region}:${var.account}:table/${var.name}-investigations"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetEncryptionConfiguration", "s3:GetBucketPublicAccessBlock"]
        Resource = "arn:aws:s3:::${var.name}-${var.account}-reports"
      },
      {
        Effect   = "Allow"
        Action   = ["ecr:DescribeRepositories", "ecr:DescribeImages"]
        Resource = "arn:aws:ecr:${var.region}:${var.account}:repository/${var.name}"
      }
    ]
  })
}

resource "aws_eks_pod_identity_association" "sentinel" {
  count                = var.sentinel ? 1 : 0
  cluster_name         = aws_eks_cluster.main.name
  namespace            = "sentinel"
  service_account      = "sentinel"
  role_arn             = aws_iam_role.sentinel[count.index].arn
  disable_session_tags = false
  depends_on           = [aws_eks_addon.pod_identity, aws_iam_role_policy.sentinel, aws_iam_role_policy.telemetry]
}

resource "aws_iam_role" "nemotron" {
  count       = var.sentinel ? 1 : 0
  name_prefix = "${substr(var.name, 0, 28)}-nemotron-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn"            = aws_eks_cluster.main.arn
          "aws:RequestTag/kubernetes-namespace"       = "sentinel"
          "aws:RequestTag/kubernetes-service-account" = "nemotron"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "nemotron" {
  count = var.sentinel ? 1 : 0
  name  = "nemotron-models-readonly"
  role  = aws_iam_role.nemotron[count.index].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.models[count.index].arn
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.models[count.index].arn}/*"
      }
    ]
  })
}

resource "aws_eks_pod_identity_association" "nemotron" {
  count                = var.sentinel ? 1 : 0
  cluster_name         = aws_eks_cluster.main.name
  namespace            = "sentinel"
  service_account      = "nemotron"
  role_arn             = aws_iam_role.nemotron[count.index].arn
  disable_session_tags = false
  depends_on           = [aws_eks_addon.pod_identity, aws_iam_role_policy.nemotron]
}

output "vector_bucket" { value = one(aws_s3vectors_vector_bucket.sentinel[*].vector_bucket_name) }
output "vector_index" { value = one(aws_s3vectors_index.runbooks[*].index_name) }
output "report_bucket" { value = one(aws_s3_bucket.reports[*].bucket) }
output "model_bucket" { value = one(aws_s3_bucket.models[*].bucket) }
output "table" { value = one(aws_dynamodb_table.investigations[*].name) }
