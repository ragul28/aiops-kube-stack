mock_provider "helm" {}

variables {
  context                      = "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops"
  kubeconfig                   = "/tmp/example"
  karpenter_interruption_queue = "sentinelops-karpenter-interruption"
  karpenter_instance_profile   = "sentinelops-karpenter-node-demo"
  settings = {
    registry      = "123456789012.dkr.ecr.us-west-2.amazonaws.com/sentinelops"
    region        = "us-west-2"
    vector_bucket = "demo-vectors"
    vector_index  = "runbooks"
    report_bucket = "demo-reports"
    model_bucket  = "demo-models"
    table         = "investigations"
  }
}

run "serving_stack_enabled" {
  command = plan

  assert {
    condition = (
      length(helm_release.cert_manager) == 1 &&
      length(helm_release.envoy_gateway) == 1 &&
      length(helm_release.envoy_ai_gateway_crds) == 1 &&
      length(helm_release.envoy_ai_gateway) == 1 &&
      length(helm_release.lws) == 1 &&
      length(helm_release.kserve_llmisvc_crd) == 1 &&
      length(helm_release.kserve_llmisvc_resources) == 1 &&
      length(helm_release.kserve_runtime_configs) == 1 &&
      length(helm_release.prometheus) == 1 &&
      length(helm_release.keda) == 1 &&
      length(helm_release.serving_gateway) == 1
    )
    error_message = "Expected full KServe + llm-d + Envoy Gateway + LWS + Prometheus + KEDA serving stack when serving_enabled=true."
  }

  assert {
    condition = (
      yamldecode(helm_release.kserve_llmisvc_resources[0].values[0]).kserve.controller.gateway.ingressGateway.enableGatewayApi &&
      yamldecode(helm_release.kserve_llmisvc_resources[0].values[0]).kserve.controller.gateway.ingressGateway.className == "envoy" &&
      yamldecode(helm_release.kserve_llmisvc_resources[0].values[0]).kserve.llmisvc.createGIECRDs &&
      yamldecode(helm_release.kserve_runtime_configs[0].values[0]).kserve.llmisvcConfigs.enabled &&
      !yamldecode(helm_release.kserve_runtime_configs[0].values[0]).kserve.servingruntime.enabled &&
      yamldecode(helm_release.serving_gateway[0].values[0]).envoyServiceName == "sentinel-inference-gateway" &&
      !yamldecode(helm_release.prometheus[0].values[0]).grafana.enabled &&
      !yamldecode(helm_release.prometheus[0].values[0]).alertmanager.enabled
    )
    error_message = "KServe must configure Envoy Gateway API + GIE CRDs + llmisvcConfigs, private gateway name, and minimal Prometheus."
  }
}

run "serving_stack_disabled" {
  command = plan

  variables {
    serving_enabled = false
  }

  assert {
    condition = (
      length(helm_release.cert_manager) == 0 &&
      length(helm_release.envoy_gateway) == 0 &&
      length(helm_release.kserve_llmisvc_resources) == 0 &&
      length(helm_release.prometheus) == 0 &&
      length(helm_release.keda) == 0 &&
      length(helm_release.serving_gateway) == 0
    )
    error_message = "Disabling serving_enabled must cleanly omit the KServe, Envoy, Prometheus, and KEDA releases for rollback."
  }
}
