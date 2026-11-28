.PHONY: setup setup-rtc dev-fake dev-rtc check build eval-browser eval-rtc
setup:
	python -m pip install -e '.[dev]'
	npm ci
dev-fake:
	python scripts/dev.py
setup-rtc:
	python -m pip install -e '.[dev,rtc]'
	npm ci
dev-rtc:
	python scripts/dev.py --livekit
eval-rtc:
	python eval/livekit_smoke.py
check:
	python -m ruff check services scripts eval
	python -m pytest -q
	npm run typecheck
	npm test
build:
	npm run build
eval-browser:
	python eval/browser_smoke.py
