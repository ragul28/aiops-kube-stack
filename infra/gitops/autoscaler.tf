variable "autoscaling_enabled" {
  description = "Deploy legacy Cluster Autoscaler for Sentinel's EKS node groups (mutually exclusive with Karpenter)."
  type        = bool
  default     = false
}

resource "helm_release" "autoscaler" {
  count      = var.autoscaling_enabled && !var.karpenter_enabled ? 1 : 0
  name       = "cluster-autoscaler"
  namespace  = "kube-system"
  repository = "https://kubernetes.github.io/autoscaler"
  chart      = "cluster-autoscaler"
  version    = "9.61.0"
  atomic     = true
  values = [yamlencode({
    fullnameOverride = "cluster-autoscaler"
    cloudProvider    = "aws"
    awsRegion        = split(":", var.context)[3]
    autoDiscovery = {
      clusterName = split("/", var.context)[1]
      tags = [
        "k8s.io/cluster-autoscaler/enabled=true",
        "k8s.io/cluster-autoscaler/{{ .Values.autoDiscovery.clusterName }}=owned"
      ]
    }
    # The image minor must match the EKS control plane.
    image     = { tag = "v1.36.2" }
    rbac      = { serviceAccount = { name = "cluster-autoscaler" } }
    extraEnv  = { AWS_EC2_METADATA_DISABLED = "true" }
    resources = { requests = { cpu = "100m", memory = "300Mi" } }
  })]
}

resource "helm_release" "metrics_server" {
  name       = "metrics-server"
  namespace  = "kube-system"
  repository = "https://kubernetes-sigs.github.io/metrics-server/"
  chart      = "metrics-server"
  version    = "3.14.0"
  atomic     = true
  values = [yamlencode({
    apiService = { insecureSkipTLSVerify = false }
    tls        = { type = "helm" }
  })]
}
