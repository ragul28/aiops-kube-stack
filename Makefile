.PHONY: check run image
check:
	bash scripts/test-release.sh
	python3 -m unittest -v
	python3 train.py
	helm lint --strict chart
	helm template demand chart >/dev/null

run:
	python3 train.py
	python3 serve.py

image:
	docker build -t localhost/demand:demo .

.PHONY: check-infra
check-infra:
	terraform fmt -check -recursive infra
	@set -e; for root in infra/cluster infra/releases; do \
		terraform -chdir=$$root init -backend=false -input=false -lockfile=readonly; \
		terraform -chdir=$$root validate; \
		terraform -chdir=$$root test; \
	done
