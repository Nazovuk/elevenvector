PYTHON ?= python3
PYTHON_EXEC := $(if $(findstring /,$(PYTHON)),$(abspath $(PYTHON)),$(PYTHON))

.PHONY: verify repository-sanity secret-guard python-test python-lint python-format-check typecheck

verify: repository-sanity secret-guard python-lint python-format-check python-test typecheck

repository-sanity:
	$(PYTHON_EXEC) tools/repository_sanity.py

secret-guard:
	$(PYTHON_EXEC) tools/secret_guard.py

python-test:
	cd python && $(PYTHON_EXEC) -m pytest

python-lint:
	cd python && $(PYTHON_EXEC) -m ruff check src tests

python-format-check:
	cd python && $(PYTHON_EXEC) -m ruff format --check src tests

typecheck:
	npm run typecheck
