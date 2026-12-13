.DEFAULT_GOAL := help

PYTHON ?= python3
VENV ?= .venv
ADDRESS ?= 127.0.0.1:8000
DJANGO_DEBUG ?= 1
UV ?= $(shell command -v uv 2>/dev/null)

VENV_PYTHON := $(VENV)/bin/python
DEPS := $(VENV)/.requirements-installed
MANAGE := DJANGO_DEBUG=$(DJANGO_DEBUG) "$(VENV_PYTHON)" manage.py

.PHONY: help run build test

help:
	@printf '%s\n' \
		'make help   Show available commands' \
		'make run    Apply migrations and start the Django development server' \
		'make build  Install dependencies and collect static files' \
		'make test   Run the Django test suite in an isolated database'

run: $(DEPS)
	$(MANAGE) migrate
	$(MANAGE) runserver $(ADDRESS)

build: $(DEPS)
	$(MANAGE) collectstatic --noinput

test: $(DEPS)
	DJANGO_DEBUG=1 "$(VENV_PYTHON)" manage.py test

$(VENV_PYTHON):
ifdef UV
	"$(UV)" venv --python "$(PYTHON)" "$(VENV)"
else
	"$(PYTHON)" -m venv "$(VENV)"
endif

$(DEPS): requirements.txt $(VENV_PYTHON)
ifdef UV
	"$(UV)" pip install --python "$(VENV_PYTHON)" -r "$<"
else
	"$(VENV_PYTHON)" -m pip install -r "$<"
endif
	touch "$@"
