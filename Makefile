UV ?= uv
PYTHON ?= 3.12
MODEL ?= qwen3:4b

.PHONY: setup capture serve serve-live test verify
setup:
	$(UV) sync --locked --python $(PYTHON)
	ollama pull $(MODEL)
	.venv/bin/playwright install chromium

capture:
	.venv/bin/talent-scout capture

serve:
	@if command -v sandbox-exec >/dev/null 2>&1; then \
	    sandbox-exec -f scripts/loopback.sb .venv/bin/talent-scout serve; \
	else .venv/bin/talent-scout serve; fi

serve-live:
	.venv/bin/talent-scout serve --live

test:
	@if command -v sandbox-exec >/dev/null 2>&1; then \
	    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 sandbox-exec -f scripts/loopback.sb .venv/bin/pytest -p no:cacheprovider --strict-config -q; \
	else PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/pytest -p no:cacheprovider --strict-config -q; fi

verify: test
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/mypy
	node --check src/talent_scout/web/app.js
	$(UV) build
