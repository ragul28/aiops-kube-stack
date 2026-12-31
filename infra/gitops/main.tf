variable "kubeconfig" { type = string }
variable "context" {
  type = string
  validation {
    condition     = can(regex("^arn:aws:eks:[a-z0-9-]+:[0-9]{12}:cluster/[a-z0-9-]+$", var.context))
    error_message = "Supply the full EKS ARN."
  }
}
variable "repository" {
  type    = string
  default = "ragul28/aiops-kube-stack"
}
variable "settings" {
  type = object({
    registry      = string
    region        = string
    vector_bucket = string
    vector_index  = string
    report_bucket = string
    model_bucket  = string
    table         = string
  })
}
provider "helm" {
  kubernetes = {
    config_path    = var.kubeconfig
    config_context = var.context
  }
}

resource "helm_release" "nvidia" {
  name       = "nvidia"
  namespace  = "kube-system"
  repository = "https://nvidia.github.io/k8s-device-plugin"
  chart      = "nvidia-device-plugin"
  version    = "0.20.2"
  atomic     = true
  values = [yamlencode({
    nodeSelector = { workload = "gpu" }
    affinity     = null
  })]
}

resource "helm_release" "flux" {
  name             = "flux"
  namespace        = "flux-system"
  create_namespace = true
  repository       = "https://fluxcd-community.github.io/helm-charts"
  chart            = "flux2"
  version          = "2.20.0"
  atomic           = true
  values = [yamlencode({
    imageAutomationController = { create = false }
    imageReflectionController = { create = false }
    helmController            = { create = false }
    notificationController    = { create = false }
    sourceWatcher             = { create = false }
  })]
}

resource "helm_release" "sync" {
  name      = "sentinel-sync"
  namespace = "flux-system"
  chart     = "${path.module}/bootstrap"
  atomic    = true
  values = [yamlencode({
    repository = var.repository
    settings   = var.settings
    revision   = sha256(join("", [for f in sort(tolist(fileset("${path.module}/bootstrap/templates", "**"))) : filesha256("${path.module}/bootstrap/templates/${f}")]))
  })]
  depends_on = [
    helm_release.flux,
    helm_release.nvidia,
    helm_release.metrics_server,
    helm_release.serving_gateway,
    helm_release.keda,
  ]
  lifecycle {
    precondition {
      condition     = startswith(var.settings.registry, "${split(":", var.context)[4]}.dkr.ecr.${split(":", var.context)[3]}.amazonaws.com/") && split(":", var.context)[3] == var.settings.region
      error_message = "ECR and EKS must use the same account and region."
    }
  }
}
