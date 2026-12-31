variable "serving_enabled" {
  description = "Deploy KServe LLMInferenceService, llm-d, private Envoy Gateway, LeaderWorkerSet, minimal Prometheus, and KEDA."
  type        = bool
  default     = true
}

resource "helm_release" "cert_manager" {
  count            = var.serving_enabled ? 1 : 0
  name             = "cert-manager"
  namespace        = "cert-manager"
  create_namespace = true
  repository       = "https://charts.jetstack.io"
  chart            = "cert-manager"
  version          = "v1.17.0"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    crds         = { enabled = true }
    nodeSelector = { workload = "cpu" }
    resources = {
      requests = { cpu = "50m", memory = "96Mi" }
      limits   = { memory = "256Mi" }
    }
    webhook = {
      nodeSelector = { workload = "cpu" }
      resources = {
        requests = { cpu = "25m", memory = "64Mi" }
        limits   = { memory = "128Mi" }
      }
    }
    cainjector = {
      nodeSelector = { workload = "cpu" }
      resources = {
        requests = { cpu = "50m", memory = "96Mi" }
        limits   = { memory = "256Mi" }
      }
    }
  })]
}

resource "helm_release" "envoy_gateway" {
  count            = var.serving_enabled ? 1 : 0
  name             = "eg"
  namespace        = "envoy-gateway-system"
  create_namespace = true
  repository       = "oci://docker.io/envoyproxy"
  chart            = "gateway-helm"
  version          = "1.8.1"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    deployment = {
      envoyGateway = {
        resources = {
          requests = { cpu = "100m", memory = "256Mi" }
          limits   = { memory = "768Mi" }
        }
      }
      pod = {
        nodeSelector = { workload = "cpu" }
      }
    }
    certgen = {
      job = {
        pod = {
          nodeSelector = { workload = "cpu" }
        }
      }
    }
    config = {
      envoyGateway = {
        gateway = {
          controllerName = "gateway.envoyproxy.io/gatewayclass-controller"
        }
        logging = {
          level = { default = "info" }
        }
        provider = {
          type = "Kubernetes"
        }
        extensionApis = {
          enableEnvoyPatchPolicy = true
          enableBackend          = true
        }
        extensionManager = {
          hooks = {
            xdsTranslator = {
              translation = {
                listener = { includeAll = true }
                route    = { includeAll = true }
                cluster  = { includeAll = true }
                secret   = { includeAll = true }
              }
              post = ["Translation", "Cluster", "Route"]
            }
          }
          backendResources = [{
            group   = "inference.networking.k8s.io"
            kind    = "InferencePool"
            version = "v1"
          }]
          service = {
            fqdn = {
              hostname = "ai-gateway-controller.envoy-ai-gateway-system.svc.cluster.local"
              port     = 1063
            }
          }
        }
      }
    }
  })]
}

resource "helm_release" "envoy_ai_gateway_crds" {
  count            = var.serving_enabled ? 1 : 0
  name             = "aieg-crd"
  namespace        = "envoy-ai-gateway-system"
  create_namespace = true
  repository       = "oci://docker.io/envoyproxy"
  chart            = "ai-gateway-crds-helm"
  version          = "v1.1.0"
  atomic           = true
  timeout          = 300
  depends_on       = [helm_release.envoy_gateway]
}

resource "helm_release" "envoy_ai_gateway" {
  count            = var.serving_enabled ? 1 : 0
  name             = "aieg"
  namespace        = "envoy-ai-gateway-system"
  create_namespace = true
  repository       = "oci://docker.io/envoyproxy"
  chart            = "ai-gateway-helm"
  version          = "v1.1.0"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    controller = {
      nodeSelector = { workload = "cpu" }
      resources = {
        requests = { cpu = "100m", memory = "128Mi" }
        limits   = { memory = "512Mi" }
      }
    }
  })]
  depends_on = [helm_release.envoy_ai_gateway_crds]
}

resource "helm_release" "lws" {
  count            = var.serving_enabled ? 1 : 0
  name             = "lws"
  namespace        = "lws-system"
  create_namespace = true
  repository       = "oci://registry.k8s.io/lws/charts"
  chart            = "lws"
  version          = "1.1.0"
  atomic           = true
  timeout          = 600
  depends_on       = [helm_release.cert_manager]
}

resource "helm_release" "kserve_llmisvc_crd" {
  count            = var.serving_enabled ? 1 : 0
  name             = "kserve-llmisvc-crd"
  namespace        = "kserve"
  create_namespace = true
  chart            = "https://github.com/kserve/kserve/releases/download/v0.21.0/helm-chart-kserve-llmisvc-crd-v0.21.0.tgz"
  atomic           = true
  timeout          = 300
}

resource "helm_release" "kserve_llmisvc_resources" {
  count            = var.serving_enabled ? 1 : 0
  name             = "kserve-llmisvc-resources"
  namespace        = "kserve"
  create_namespace = true
  chart            = "https://github.com/kserve/kserve/releases/download/v0.21.0/helm-chart-kserve-llmisvc-resources-v0.21.0.tgz"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    kserve = {
      version = "v0.21.0"
      controller = {
        deploymentMode = "Standard"
        gateway = {
          ingressGateway = {
            enableGatewayApi = true
            className        = "envoy"
            kserveGateway    = "kserve/kserve-ingress-gateway"
          }
        }
      }
      llmisvc = {
        createGIECRDs = true
        controller = {
          imagePullPolicy = "IfNotPresent"
          nodeSelector    = { workload = "cpu" }
          resources = {
            requests = { cpu = "100m", memory = "256Mi" }
            limits   = { cpu = "500m", memory = "512Mi" }
          }
        }
      }
    }
  })]
  depends_on = [
    helm_release.cert_manager,
    helm_release.envoy_ai_gateway,
    helm_release.lws,
    helm_release.kserve_llmisvc_crd,
  ]
}

resource "helm_release" "kserve_runtime_configs" {
  count     = var.serving_enabled ? 1 : 0
  name      = "kserve-runtime-configs"
  namespace = "kserve"
  chart     = "https://github.com/kserve/kserve/releases/download/v0.21.0/helm-chart-kserve-runtime-configs-v0.21.0.tgz"
  atomic    = true
  timeout   = 600
  values = [yamlencode({
    kserve = {
      version        = "v0.21.0"
      servingruntime = { enabled = false }
      llmisvcConfigs = { enabled = true }
    }
  })]
  depends_on = [helm_release.kserve_llmisvc_resources]
}

resource "helm_release" "prometheus" {
  count            = var.serving_enabled ? 1 : 0
  name             = "prometheus"
  namespace        = "monitoring"
  create_namespace = true
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  version          = "83.4.0"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    grafana               = { enabled = false }
    alertmanager          = { enabled = false }
    nodeExporter          = { enabled = false }
    kubeStateMetrics      = { enabled = false }
    kubeApiServer         = { enabled = false }
    kubeControllerManager = { enabled = false }
    kubeEtcd              = { enabled = false }
    kubeProxy             = { enabled = false }
    kubeScheduler         = { enabled = false }
    coreDns               = { enabled = false }
    kubelet               = { enabled = false }
    defaultRules          = { create = false }
    prometheusOperator = {
      nodeSelector = { workload = "cpu" }
      resources = {
        requests = { cpu = "50m", memory = "128Mi" }
        limits   = { memory = "256Mi" }
      }
      admissionWebhooks = {
        patch = {
          nodeSelector = { workload = "cpu" }
        }
      }
    }
    prometheus = {
      prometheusSpec = {
        nodeSelector                            = { workload = "cpu" }
        retention                               = "6h"
        scrapeInterval                          = "15s"
        serviceMonitorSelectorNilUsesHelmValues = false
        podMonitorSelectorNilUsesHelmValues     = false
        resources = {
          requests = { cpu = "100m", memory = "256Mi" }
          limits   = { cpu = "500m", memory = "512Mi" }
        }
        additionalScrapeConfigs = [{
          job_name        = "kubernetes-pods-annotated"
          scrape_interval = "15s"
          kubernetes_sd_configs = [{
            role       = "pod"
            namespaces = { names = ["sentinel"] }
          }]
          relabel_configs = [
            {
              source_labels = ["__meta_kubernetes_pod_annotation_prometheus_io_scrape"]
              action        = "keep"
              regex         = "true"
            },
            {
              source_labels = ["__address__", "__meta_kubernetes_pod_annotation_prometheus_io_port"]
              action        = "replace"
              regex         = "([^:]+)(?::\\d+)?;(\\d+)"
              replacement   = "$1:$2"
              target_label  = "__address__"
            },
            {
              source_labels = ["__meta_kubernetes_pod_annotation_prometheus_io_path"]
              action        = "replace"
              target_label  = "__metrics_path__"
              regex         = "(.+)"
            },
            {
              source_labels = ["__meta_kubernetes_namespace"]
              action        = "replace"
              target_label  = "namespace"
            },
            {
              source_labels = ["__meta_kubernetes_pod_name"]
              action        = "replace"
              target_label  = "pod"
            },
          ]
        }]
      }
    }
  })]
}

resource "helm_release" "keda" {
  count            = var.serving_enabled ? 1 : 0
  name             = "keda"
  namespace        = "keda"
  create_namespace = true
  repository       = "https://kedacore.github.io/charts"
  chart            = "keda"
  version          = "2.20.2"
  atomic           = true
  timeout          = 600
  values = [yamlencode({
    nodeSelector = { workload = "cpu" }
    resources = {
      operator = {
        requests = { cpu = "50m", memory = "128Mi" }
        limits   = { memory = "512Mi" }
      }
      metricServer = {
        requests = { cpu = "50m", memory = "128Mi" }
        limits   = { memory = "512Mi" }
      }
      webhooks = {
        requests = { cpu = "25m", memory = "64Mi" }
        limits   = { memory = "256Mi" }
      }
    }
  })]
  depends_on = [helm_release.prometheus]
}

resource "helm_release" "serving_gateway" {
  count     = var.serving_enabled ? 1 : 0
  name      = "serving-gateway"
  namespace = "kserve"
  chart     = "${path.module}/serving-gateway"
  atomic    = true
  timeout   = 300
  values = [yamlencode({
    gatewayNamespace = "kserve"
    gatewayName      = "kserve-ingress-gateway"
    gatewayClassName = "envoy"
    envoyServiceName = "sentinel-inference-gateway"
    revision         = sha256(join("", [for f in sort(tolist(fileset("${path.module}/serving-gateway/templates", "**"))) : filesha256("${path.module}/serving-gateway/templates/${f}")]))
  })]
  depends_on = [
    helm_release.envoy_ai_gateway,
    helm_release.kserve_runtime_configs,
  ]
}
