.PHONY: dev build-ui test eval install-desktop

PYTHON := .venv/bin/python
PYTEST := $(PYTHON) -m pytest

dev:
	MUON_DEV_SERVER=http://localhost:5173 $(PYTHON) -m muon.main

run: build-ui
	$(PYTHON) -m muon.main

quick-search:
	$(PYTHON) -m muon.main --quick-search

build-ui:
	cd ui && npm run build

test:
	$(PYTEST) tests/unit tests/integration

eval:
	$(PYTHON) tests/evals/run_eval.py

install-desktop:
	mkdir -p ~/.local/share/applications ~/.local/share/icons/hicolor/scalable/apps
	cp assets/muon.svg ~/.local/share/icons/hicolor/scalable/apps/muon.svg
	sed "s|Exec=muon|Exec=$(PWD)/.venv/bin/muon|g" assets/muon.desktop > ~/.local/share/applications/muon.desktop
	update-desktop-database ~/.local/share/applications 2>/dev/null || true
