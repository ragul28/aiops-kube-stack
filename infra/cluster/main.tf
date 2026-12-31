variable "account" {
  type = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account))
    error_message = "Supply the expected 12-digit AWS account."
  }
}

variable "region" {
  type    = string
  default = "us-west-2"
}

variable "operator_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.operator_cidr)) && endswith(var.operator_cidr, "/32")
    error_message = "Specify the operator public IPv4 address with /32."
  }
}

variable "name" {
  type    = string
  default = "demand-sandbox"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,39}$", var.name))
    error_message = "Use 3 to 40 lowercase letters, digits or hyphens, starting with a letter."
  }
}

variable "sentinel" {
  type    = bool
  default = false
}

variable "gpu" {
  type    = bool
  default = true
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account]
  default_tags {
    tags = { Project = var.name }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

resource "aws_vpc" "main" {
  cidr_block           = "10.82.0.0/16"
  enable_dns_hostnames = true
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_subnet" "nodes" {
  count                   = 3
  vpc_id                  = aws_vpc.main.id
  availability_zone       = sort(data.aws_availability_zones.available.names)[count.index]
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index)
  map_public_ip_on_launch = true
}

resource "aws_route_table_association" "nodes" {
  count          = 3
  subnet_id      = aws_subnet.nodes[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_ecr_repository" "app" {
  name                 = var.name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false
}

resource "aws_iam_role" "service" {
  for_each    = { cluster = "eks", node = "ec2" }
  name_prefix = "${var.name}-${each.key}-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "${each.value}.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "service" {
  for_each = {
    AmazonEKSClusterPolicy             = "cluster"
    AmazonEKSWorkerNodePolicy          = "node"
    AmazonEKS_CNI_Policy               = "node"
    AmazonEC2ContainerRegistryPullOnly = "node"
  }
  role       = aws_iam_role.service[each.value].name
  policy_arn = "arn:aws:iam::aws:policy/${each.key}"
}

resource "aws_eks_cluster" "main" {
  name                          = var.name
  version                       = "1.36"
  role_arn                      = aws_iam_role.service["cluster"].arn
  bootstrap_self_managed_addons = false
  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = true
  }
  vpc_config {
    subnet_ids              = aws_subnet.nodes[*].id
    endpoint_private_access = true
    endpoint_public_access  = true
    public_access_cidrs     = [var.operator_cidr]
  }
  depends_on = [aws_iam_role_policy_attachment.service, aws_route_table_association.nodes]
}

resource "aws_eks_addon" "network" {
  for_each     = toset(["vpc-cni", "kube-proxy"])
  cluster_name = aws_eks_cluster.main.name
  addon_name   = each.key
}

resource "aws_eks_node_group" "pool" {
  for_each        = var.gpu ? toset(["cpu", "gpu"]) : toset(["cpu"])
  cluster_name    = aws_eks_cluster.main.name
  node_group_name = each.key
  node_role_arn   = aws_iam_role.service["node"].arn
  subnet_ids      = aws_subnet.nodes[*].id
  capacity_type   = each.key == "gpu" ? "SPOT" : "ON_DEMAND"
  instance_types  = each.key == "gpu" ? (var.sentinel ? ["g6e.2xlarge", "g6e.xlarge"] : ["g4dn.xlarge", "g6.xlarge", "g5.xlarge"]) : (var.sentinel ? ["t3.large"] : ["t3.medium"])
  ami_type        = each.key == "gpu" ? "AL2023_x86_64_NVIDIA" : "AL2023_x86_64_STANDARD"
  disk_size       = each.key == "gpu" ? (var.sentinel ? 160 : 50) : (var.sentinel ? 40 : 20)
  scaling_config {
    min_size     = each.key == "gpu" ? 0 : 1
    desired_size = 1
    max_size     = 1
  }
  dynamic "taint" {
    for_each = each.key == "gpu" ? [1] : []
    content {
      key    = "nvidia.com/gpu"
      value  = "true"
      effect = "NO_SCHEDULE"
    }
  }
  depends_on = [aws_eks_addon.network]
}

resource "aws_eks_addon" "dns" {
  cluster_name = aws_eks_cluster.main.name
  addon_name   = "coredns"
  depends_on   = [aws_eks_node_group.pool["cpu"]]
}

output "cluster" { value = aws_eks_cluster.main.name }
output "context" { value = aws_eks_cluster.main.arn }
output "repository" { value = aws_ecr_repository.app.name }
output "url" { value = aws_ecr_repository.app.repository_url }
