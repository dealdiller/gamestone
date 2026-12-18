# Выделенный профиль на Mac. На Linux используется обычный Docker.
ifneq ($(wildcard $(HOME)/.colima/gamestone/colima.yaml),)
export DOCKER_CONTEXT ?= colima-gamestone
endif

.PHONY: up check status logs down dev
up:
ifeq ($(DOCKER_CONTEXT),colima-gamestone)
	@colima status gamestone >/dev/null 2>&1 || colima start gamestone --activate=false
endif
	docker compose config --quiet
	docker compose up --build --wait --wait-timeout 60
	@echo "http://$$(docker compose port web 8080)"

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
