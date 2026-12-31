.PHONY: check image
check: check-sentinel
	python3 -m unittest -v test_regions

image:
	docker build -f sentinel/Dockerfile -t sentinel:verified .

.PHONY: check-infra
check-infra:
	terraform fmt -check -recursive infra
	@set -e; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
		for key in $$(env | sed -n 's/^\(TF_VAR_[a-zA-Z0-9_]*\)=.*/\1/p'); do unset "$$key"; done; \
		for root in infra/cluster infra/delivery infra/gitops infra/state; do \
		export TF_DATA_DIR="$$tmp/$$(basename $$root)"; \
		terraform -chdir=$$root init -backend=false -input=false -lockfile=readonly; \
		terraform -chdir=$$root validate; \
		terraform -chdir=$$root test; \
	done

.PHONY: check-sentinel
check-sentinel:
	python3 -m unittest discover -s sentinel -t . -v
	python3 -m unittest discover -s sandbox-runner -t sandbox-runner -v
	helm lint --strict infra/gitops/bootstrap
	helm lint --strict infra/gitops/karpenter-pools
	helm lint --strict infra/gitops/serving-gateway
	kubectl kustomize gitops/sentinel >/dev/null
