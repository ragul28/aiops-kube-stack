mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-west-2a", "us-west-2b", "us-west-2c"] }
  }
}

variables {
  account       = "123456789012"
  operator_cidr = "192.0.2.1/32"
}

run "serving_stage1" {
  command = plan

  variables { sentinel = true }

  override_resource {
    override_during = plan
    target          = aws_vpc.main
    values = {
      id = "vpc-0123456789abcdef0"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_route_table.public
    values = {
      id = "rtb-0123456789abcdef0"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_eks_cluster.main
    values = {
      arn = "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops"
    }
  }

  override_resource {
    override_during = plan
    target          = aws_s3_bucket.models[0]
    values = {
      arn = "arn:aws:s3:::sentinelops-123456789012-models"
      id  = "sentinelops-123456789012-models"
    }
  }

  assert {
    condition = (
      toset(keys(aws_vpc_endpoint.gateway)) == toset(["s3", "dynamodb"]) &&
      alltrue([
        for key in ["s3", "dynamodb"] :
        aws_vpc_endpoint.gateway[key].vpc_id == aws_vpc.main.id &&
        aws_vpc_endpoint.gateway[key].vpc_endpoint_type == "Gateway" &&
        aws_vpc_endpoint.gateway[key].service_name == "com.amazonaws.${var.region}.${key}" &&
        aws_vpc_endpoint.gateway[key].route_table_ids == toset([aws_route_table.public.id])
      ])
    )
    error_message = "Both s3 and dynamodb Gateway VPC endpoints must attach to aws_route_table.public.id."
  }

  assert {
    condition = (
      aws_s3_bucket.models[0].bucket == "sentinelops-123456789012-models" &&
      aws_s3_bucket_public_access_block.models[0].block_public_acls &&
      aws_s3_bucket_public_access_block.models[0].block_public_policy &&
      aws_s3_bucket_public_access_block.models[0].ignore_public_acls &&
      aws_s3_bucket_public_access_block.models[0].restrict_public_buckets &&
      one(one(aws_s3_bucket_server_side_encryption_configuration.models[0].rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256" &&
      output.model_bucket == "sentinelops-123456789012-models"
    )
    error_message = "Private encrypted models bucket and full public access block must exist when sentinel=true."
  }

  assert {
    condition = (
      aws_eks_pod_identity_association.nemotron[0].namespace == "sentinel" &&
      aws_eks_pod_identity_association.nemotron[0].service_account == "nemotron" &&
      aws_eks_pod_identity_association.nemotron[0].disable_session_tags == false &&
      alltrue([
        for s in jsondecode(aws_iam_role_policy.nemotron[0].policy).Statement :
        s.Effect == "Allow"
      ]) &&
      toset(flatten([for s in jsondecode(aws_iam_role_policy.nemotron[0].policy).Statement : s.Action])) == toset(["s3:GetObject", "s3:ListBucket"]) &&
      !contains(flatten([for s in jsondecode(aws_iam_role_policy.nemotron[0].policy).Statement : s.Action]), "s3:PutObject") &&
      !contains(flatten([for s in jsondecode(aws_iam_role_policy.nemotron[0].policy).Statement : s.Action]), "s3:DeleteObject")
    )
    error_message = "Pod Identity sentinel/nemotron must exist with strictly read-only s3:GetObject and s3:ListBucket permissions."
  }
}

run "serving_sentinel_disabled" {
  command = plan

  variables { sentinel = false }

  assert {
    condition = (
      length(aws_s3_bucket.models) == 0 &&
      length(aws_iam_role.nemotron) == 0 &&
      length(aws_eks_pod_identity_association.nemotron) == 0 &&
      output.model_bucket == null
    )
    error_message = "Disabling sentinel must omit the models bucket and nemotron Pod Identity resources."
  }
}
