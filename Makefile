# Выделенный профиль на Mac. На Linux используется обычный Docker.
ifneq ($(wildcard $(HOME)/.colima/gamestone/colima.yaml),)
export DOCKER_CONTEXT ?= colima-gamestone
endif

.PHONY: docker-ready up check status logs down dev
up: docker-ready
	docker compose config --quiet
	docker compose up --build --wait --wait-timeout 60
	@echo "http://$$(docker compose port web 8080)"

docker-ready:
ifeq ($(DOCKER_CONTEXT),colima-gamestone)
	@colima status gamestone >/dev/null 2>&1 || colima start gamestone --activate=false
endif

check: up
	sh scripts/smoke.sh "http://$$(docker compose port web 8080)"

status:
	docker compose ps

logs:
	docker compose logs --tail 100 web

down:
	docker compose down

dev:
	node --env-file-if-exists=.env --watch server.mjs

INFRA = docker compose --env-file infra/.env.local -f infra/docker-compose.yml

.PHONY: infra-up infra-check infra-status infra-logs infra-down infra-test infra-test-providers steam-id firstmail-check
infra/.env.local:
	sh scripts/configure-infra.sh

infra-up: docker-ready infra/.env.local
	$(INFRA) config --quiet
	$(INFRA) build fastapi_backend
	$(INFRA) up --no-build --wait --wait-timeout 120
	@echo "http://127.0.0.1:8000/"

infra-check: infra-up
	curl -fsS --retry 3 --retry-connrefused --max-time 10 http://127.0.0.1:8000/healthz
	@echo
	curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:8000/docs
	curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:8000/

infra-test: infra-check
	$(INFRA) exec -T fastapi_backend python -m unittest discover -s tests -v
	$(INFRA) exec -T fastapi_backend python -m alembic check

infra-test-providers: docker-ready infra/.env.local
	$(INFRA) exec -T fastapi_backend python -m unittest discover -s tests -p test_providers.py -v

steam-id: docker-ready infra/.env.local
	$(INFRA) exec fastapi_backend python -m app.services.steam_registrator

firstmail-check: docker-ready infra/.env.local
	$(INFRA) run --rm --no-deps -T firstmail_check

infra-status:
	$(INFRA) ps

infra-logs:
	$(INFRA) logs --tail 60

infra-down:
	$(INFRA) down
