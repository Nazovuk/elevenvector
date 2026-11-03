PYTHON ?= python3
PYTHON_EXEC := $(if $(findstring /,$(PYTHON)),$(abspath $(PYTHON)),$(PYTHON))
COMPOSE ?= docker compose
DB_URL ?= postgresql://postgres@127.0.0.1:54329/elevenvector

.PHONY: verify repository-sanity secret-guard python-test acquisition-test ingestion-test feature-test model-test player-test context-test research-test registry-test market-test decision-test shadow-test bootstrap-test python-lint python-format-check typecheck \
	db-up db-wait db-migrate db-reset db-test db-down

verify: repository-sanity secret-guard python-lint python-format-check python-test weekly-test typecheck

repository-sanity:
	$(PYTHON_EXEC) tools/repository_sanity.py

secret-guard:
	$(PYTHON_EXEC) tools/secret_guard.py

python-test:
	cd python && $(PYTHON_EXEC) -m pytest

acquisition-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_acquisition.py

ingestion-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_ingestion.py

feature-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_features.py

model-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_goal_model.py

player-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_player.py

context-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_context.py

research-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_research.py

registry-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_registry.py

market-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_market.py

decision-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_decision.py

shadow-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_shadow.py

bootstrap-test:
	cd python && $(PYTHON_EXEC) -m pytest tests/test_bootstrap.py tests/test_db_safety.py tests/test_web_isolation.py

python-lint:
	cd python && $(PYTHON_EXEC) -m ruff check --no-cache src tests

python-format-check:
	cd python && $(PYTHON_EXEC) -m ruff format --check --no-cache src tests

typecheck:
	npm run typecheck

db-up:
	$(COMPOSE) up -d postgres

db-wait:
	@for attempt in $$(seq 1 30); do \
		if $(COMPOSE) exec -T postgres pg_isready -U postgres -d elevenvector >/dev/null; then exit 0; fi; \
		sleep 1; \
	done; \
	echo "PostgreSQL did not become ready within 30 seconds." >&2; \
	exit 1

db-migrate:
	$(PYTHON_EXEC) tools/db/migrate.py --environment local --database-url "$(DB_URL)"

db-reset:
	cd python && $(PYTHON_EXEC) -m elevenvector_quantitative.db_safety --operation reset --environment test --database-url "$(DB_URL)"
	$(COMPOSE) down --volumes --remove-orphans
	$(MAKE) db-up
	$(MAKE) db-wait
	$(MAKE) db-migrate

db-test: db-reset
	cd python && ELEVENVECTOR_DATABASE_URL="$(DB_URL)" $(PYTHON_EXEC) -m pytest -m database

db-down:
	$(COMPOSE) down --remove-orphans

.PHONY: weekly-test weekly-db-test
weekly-test:
	node --experimental-strip-types --test apps/web/src/lib/weekly.test.ts tools/tests/weekly-ui.cjs

weekly-db-test:
	node --experimental-strip-types --test tools/tests/weekly-read-model.mjs
