variable "karpenter_enabled" {
  description = "Deploy Karpenter controller, EC2NodeClasses, and weighted Spot/On-Demand NodePools."
  type        = bool
  default     = true
}

variable "karpenter_interruption_queue" {
  description = "SQS interruption queue name created by infra/cluster."
  type        = string
  default     = ""
}

variable "karpenter_instance_profile" {
  description = "Terraform-managed EC2 instance profile for Karpenter worker nodes."
  type        = string
  default     = ""
}

resource "helm_release" "karpenter" {
  count      = var.karpenter_enabled ? 1 : 0
  name       = "karpenter"
  namespace  = "kube-system"
  repository = "oci://public.ecr.aws/karpenter"
  chart      = "karpenter"
  version    = "1.16.0"
  atomic     = true
  values = [yamlencode({
    replicas                  = 1
    nodeSelector              = { workload = "cpu" }
    topologySpreadConstraints = []
    affinity = {
      nodeAffinity = {
        requiredDuringSchedulingIgnoredDuringExecution = {
          nodeSelectorTerms = [{
            matchExpressions = [{
              key      = "karpenter.sh/nodepool"
              operator = "DoesNotExist"
            }]
          }]
        }
      }
    }
    serviceAccount = { name = "karpenter" }
    settings = {
      clusterName       = split("/", var.context)[1]
      interruptionQueue = var.karpenter_interruption_queue
    }
    controller = {
      env = [{ name = "AWS_EC2_METADATA_DISABLED", value = "true" }]
      resources = {
        requests = { cpu = "150m", memory = "256Mi" }
        limits   = { memory = "512Mi" }
      }
    }
  })]
  lifecycle {
    precondition {
      condition     = length(var.karpenter_interruption_queue) > 0 && length(var.karpenter_instance_profile) > 0
      error_message = "Supply karpenter_interruption_queue and karpenter_instance_profile from infra/cluster outputs."
    }
  }
}

resource "helm_release" "karpenter_pools" {
  count     = var.karpenter_enabled ? 1 : 0
  name      = "karpenter-pools"
  namespace = "kube-system"
  chart     = "${path.module}/karpenter-pools"
  atomic    = true
  values = [yamlencode({
    clusterName     = split("/", var.context)[1]
    instanceProfile = var.karpenter_instance_profile
    revision        = sha256(join("", [for f in sort(tolist(fileset("${path.module}/karpenter-pools/templates", "**"))) : filesha256("${path.module}/karpenter-pools/templates/${f}")]))
  })]
  depends_on = [helm_release.karpenter]
}
