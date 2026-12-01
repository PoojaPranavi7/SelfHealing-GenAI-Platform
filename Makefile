PYTHON ?= python3.11

.PHONY: install lint typecheck test security all

install:
	$(PYTHON) -m pip install --upgrade "pip>=25.1"
	$(PYTHON) -m pip install -e . --group dev

lint:
	ruff check .
	ruff format --check .

typecheck:
	mypy application

test:
	pytest -q

security:
	bandit -r application
	pip-audit

all: lint typecheck test security
