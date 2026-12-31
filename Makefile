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
