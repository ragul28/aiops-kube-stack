variable "kubeconfig" {
  type = string
}

variable "context" {
  type = string
  validation {
    condition     = can(regex("^arn:aws:eks:[a-z0-9-]+:[0-9]{12}:cluster/[a-z0-9-]+$", var.context))
    error_message = "Use the full EKS cluster ARN."
  }
}

variable "image" {
  type = string
  validation {
    condition     = can(regex("^[0-9]{12}\\.dkr\\.ecr\\.[a-z0-9-]+\\.amazonaws\\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$", var.image))
    error_message = "Use a private ECR image pinned by SHA-256 digest."
  }
}

variable "gpu" {
  type    = bool
  default = true
}

provider "helm" {
  kubernetes = {
    config_path    = var.kubeconfig
    config_context = var.context
  }
}

resource "helm_release" "demand" {
  name             = "demand"
  namespace        = "demo"
  create_namespace = true
  chart            = "${path.module}/../../chart"
  atomic           = true
  values           = [yamlencode({ image = var.image })]
  lifecycle {
    precondition {
      condition     = startswith(var.image, "${split(":", var.context)[4]}.dkr.ecr.${split(":", var.context)[3]}.amazonaws.com/")
      error_message = "The image must belong to the cluster account and region."
    }
  }
}

resource "helm_release" "nvidia" {
  count      = var.gpu ? 1 : 0
  name       = "nvidia"
  namespace  = "kube-system"
  repository = "https://nvidia.github.io/k8s-device-plugin"
  chart      = "nvidia-device-plugin"
  version    = "0.20.2"
  atomic     = true
  values = [yamlencode({
    nodeSelector = { "eks.amazonaws.com/nodegroup" = "gpu" }
    affinity     = null
  })]
}
