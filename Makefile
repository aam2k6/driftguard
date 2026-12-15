# Common commands. Jenkins calls the same targets, so local runs and CI behave the same way.
SHELL := /bin/bash
IMAGE ?= ashokch11/driftguard-api
TAG ?= dev
GITLEAKS := ghcr.io/gitleaks/gitleaks:v8.30.0
# Trivy runs as the calling user (not root), so Jenkins can always overwrite its report and cache.
TRIVY_CACHE ?= $(HOME)/.cache/trivy-driftguard
TRIVY_OUT ?= $(CURDIR)
TRIVY := docker run --rm --user $$(id -u):$$(id -g) --group-add $$(stat -c %g /var/run/docker.sock) \
	-v /var/run/docker.sock:/var/run/docker.sock -v $(TRIVY_CACHE):/cache -v $(TRIVY_OUT):/out \
	aquasec/trivy:0.58.1 image --cache-dir /cache --quiet --scanners vuln
export PATH := $(HOME)/.local/bin:/usr/local/bin:$(PATH)

.PHONY: setup lint test train image compose-test site deploy recover secret-scan image-scan manifests manifests-check

setup:            ## Python environment and Ansible collections
	uv sync --frozen
	cd ansible && uv run ansible-galaxy collection install -r requirements.yml -p .collections >/dev/null

lint:
	uv run ruff check .
	uv run ruff format --check .
	$(MAKE) --no-print-directory manifests-check

manifests:         ## render k8s/*.yaml from the Ansible role templates
	cd ansible && uv run ansible-playbook render-manifests.yml >/dev/null

manifests-check:   ## fail if k8s/ does not match the templates
	$(MAKE) --no-print-directory manifests
	git diff --exit-code --stat -- k8s/ || (echo "k8s/ is out of date: run make manifests and commit" && exit 1)

test:
	uv run pytest -q

train:
	uv run python -m pipeline.train --reason initial

image:
	docker build -t $(IMAGE):$(TAG) --build-arg RELEASE=$(TAG) .

secret-scan:       ## gitleaks over the whole git history
	docker run --rm -v "$(CURDIR):/repo" $(GITLEAKS) git /repo --redact --no-banner

image-scan:        ## Trivy: fail on fixable CRITICAL vulnerabilities, list HIGH ones in trivy-report.txt
	mkdir -p $(TRIVY_CACHE)
	$(TRIVY) --severity HIGH,CRITICAL --ignore-unfixed --format table --output /out/trivy-report.txt $(IMAGE):$(TAG)
	cat $(TRIVY_OUT)/trivy-report.txt
	$(TRIVY) --severity CRITICAL --ignore-unfixed --exit-code 1 $(IMAGE):$(TAG)

compose-test:     ## start the image with Compose and run the integration tests against it
	TAG=$(TAG) docker compose -p dg-it-$(TAG) up -d --wait
	TAG=$(TAG) uv run pytest -q tests/integration; rc=$$?; \
	  TAG=$(TAG) docker compose -p dg-it-$(TAG) down -v; exit $$rc

site:
	cd ansible && uv run ansible-playbook site.yml

recover:           ## after a laptop/WSL restart: fix stuck nodes, reload Vault, start the relay
	scripts/recover.sh

deploy:
	cd ansible && IMAGE_TAG=$(TAG) uv run ansible-playbook deploy.yml
