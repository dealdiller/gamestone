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

INFRA = docker compose --env-file infra/.env -f infra/docker-compose.yml

.PHONY: infra-up infra-check infra-status infra-logs infra-down
infra/.env:
	@test ! -d infra/db_data/pgdata || { echo 'Восстановите infra/.env с исходным паролем базы'; exit 1; }
	@set -eC; umask 077; password=$$(openssl rand -hex 32); printf 'POSTGRES_PASSWORD=%s\n' "$$password" > $@

infra-up: docker-ready infra/.env
	$(INFRA) config --quiet
	$(INFRA) up --build --wait --wait-timeout 120
	@echo "http://127.0.0.1:8000/docs"

infra-check: infra-up
	curl -fsS --retry 3 --retry-connrefused --max-time 10 http://127.0.0.1:8000/healthz
	@echo
	curl -fsS --max-time 5 -o /dev/null http://127.0.0.1:8000/docs

infra-status:
	$(INFRA) ps

infra-logs:
	$(INFRA) logs --tail 60

infra-down:
	$(INFRA) down
