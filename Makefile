# Common commands. Jenkins calls the same targets, so local runs and CI behave the same way.
SHELL := /bin/bash
IMAGE ?= ashokch11/driftguard-api
TAG ?= dev
export PATH := $(HOME)/.local/bin:/usr/local/bin:$(PATH)

.PHONY: setup lint test train image compose-test site deploy recover

setup:            ## Python environment and Ansible collections
	uv sync --frozen
	cd ansible && uv run ansible-galaxy collection install -r requirements.yml -p .collections >/dev/null

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest -q

train:
	uv run python -m pipeline.train --reason initial

image:
	docker build -t $(IMAGE):$(TAG) --build-arg RELEASE=$(TAG) .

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
