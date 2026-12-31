.PHONY: build run test cluster-up deploy evidence clean help

IMAGE ?= ghcr.io/panyamhemanth/wisecow
TAG   ?= local
REGISTRY ?= ghcr.io/panyamhemanth/wisecow

help:
	@echo "  build        Build the Docker image"
	@echo "  run          Run the image locally (port 14499:4499)"
	@echo "  test         Run Python unit tests"
	@echo "  cluster-up   Create kind cluster + ingress-nginx + cert-manager + deploy"
	@echo "  deploy       Apply k8s manifests to the kind cluster"
	@echo "  evidence     Gather verification outputs into docs/evidence/"
	@echo "  clean        Delete kind cluster and stop local containers"

build:
	docker build -t $(IMAGE):$(TAG) .

run: build
	docker run -d --rm -p 14499:4499 --name wisecow-test $(IMAGE):$(TAG)
	@for i in $$(seq 1 15); do \
		if curl -fsS http://127.0.0.1:14499/ >/dev/null 2>&1; then \
			echo "Wisecow reachable on http://127.0.0.1:14499/"; exit 0; \
		fi; sleep 1; done; \
		echo "Wisecow did not become ready"; exit 1

test:
	python3 -m unittest discover -s scripts/tests -v

cluster-up: kind/kind-config.yaml scripts/bootstrap-kind.sh
	bash scripts/bootstrap-kind.sh

deploy:
	kubectl apply -k k8s/
	kubectl -n wisecow rollout status deployment/wisecow --timeout=180s

evidence: scripts/evidence.sh
	bash scripts/evidence.sh

clean:
	-kind delete cluster --name wisecow
	-docker rm -f wisecow-test 2>/dev/null || true
