VENV := $(shell dirname "$(CURDIR)")/.rope-venvs/$(shell basename "$(CURDIR)")
PYTHON := $(VENV)/bin/python
UV ?= uv
BOOTSTRAP_PYTHON ?= 3.13
TEST_PROFILE ?=
TEST_WORKERS ?= 2
EDITABLE_MODE ?=
UPG_REPOS ?=
export PYTHONDONTWRITEBYTECODE :=
export PYTHONPYCACHEPREFIX := $(VENV)/pycache
export COVERAGE_FILE := $(VENV)/.coverage

.PHONY: setup upg test test-file check check-codecov fmt build artifact-check source-ancestry source-fixture

source-fixture:
	"$(PYTHON)" -m ropetest.source_ancestry_fixtures

source-ancestry:
	test -n "$(REQUEST)"
	"$(PYTHON)" -m ropetest.source_ancestry_probe "$(REQUEST)"

setup:
	@set -eu; \
	expected_python="$$( $(UV) python find --no-project --system "$(BOOTSTRAP_PYTHON)" )"; \
	if [ -e "$(VENV)" ] || [ -L "$(VENV)" ]; then \
		if [ -L "$(VENV)" ] || [ ! -x "$(PYTHON)" ] || [ ! -f "$(VENV)/pyvenv.cfg" ]; then \
			printf 'ERROR: existing environment is not a physical venv: %s\n' "$(VENV)" >&2; \
			exit 2; \
		fi; \
		if ! "$(PYTHON)" -c 'from pathlib import Path; import sys; sys.exit(0 if Path(sys.executable).resolve() == Path(sys.argv[1]).resolve() else 2)' "$$expected_python"; then \
			printf 'ERROR: existing environment uses another Python interpreter: %s\n' "$(VENV)" >&2; \
			exit 2; \
		fi; \
	else \
		$(UV) venv --python "$$expected_python" "$(VENV)"; \
	fi
	$(UV) pip install --python "$(PYTHON)" $(if $(EDITABLE_MODE),--config-setting 'editable_mode=$(EDITABLE_MODE)') -e '$(CURDIR)[doc,dev,upg]'

upg:
	"$(PYTHON)" -m prek update --cooldown-days 7 $(foreach repo,$(UPG_REPOS),--repo "$(repo)")

test:
	@set -- --cov -v -ra -o cache_dir="$(VENV)/pytest-cache" \
		--numprocesses="$(TEST_WORKERS)" --dist=loadscope --max-worker-restart=0; \
	if [ -n "$(TEST_PROFILE)" ]; then \
		"$(PYTHON)" -c 'import cProfile, pstats, runpy, sys, traceback; exec("\n\
profiler = cProfile.Profile()\n\
profile_path = sys.argv.pop(1)\n\
original = None\n\
try:\n\
    profiler.runcall(runpy.run_module, \"pytest\", run_name=\"__main__\", alter_sys=True)\n\
except BaseException as error:\n\
    original = error\n\
    raise\n\
finally:\n\
    try:\n\
        profiler.dump_stats(profile_path)\n\
        with open(profile_path + \".txt\", \"w\", encoding=\"utf-8\") as report:\n\
            pstats.Stats(profile_path, stream=report).sort_stats(\"cumulative\").print_stats()\n\
    except BaseException as publication:\n\
        if original is None or (isinstance(original, SystemExit) and original.code in (None, 0)):\n\
            raise\n\
        traceback.print_exception(type(publication), publication, publication.__traceback__)\n\
")' "$(TEST_PROFILE)" "$$@"; \
	else \
		"$(PYTHON)" -m pytest "$$@"; \
	fi

test-file:
	test -n "$(FILE)"
	"$(PYTHON)" -m pytest -v -ra -o cache_dir="$(VENV)/pytest-cache" "$(FILE)"

check:
	"$(PYTHON)" -m pre_commit run --all-files

check-codecov:
	curl --fail-with-body --data-binary @.github/codecov.yml https://api.codecov.io/validate

fmt:
	"$(PYTHON)" -m pre_commit run black --all-files
	"$(PYTHON)" -m pre_commit run isort --all-files

build:
	"$(PYTHON)" -m build "$(CURDIR)"
	$(MAKE) artifact-check

artifact-check:
	"$(PYTHON)" "$(CURDIR)/ropetest/package_artifact_contract.py"

# Upstream changelog and documentation maintenance (bin/changelog.py).
CHANGELOG = "$(PYTHON)" bin/changelog.py
ENTRIES != ls changelog.d/[0-9]*.md 2>/dev/null || true

.PHONY: help changelog-add changelog-preview changelog docs release FORCE

help:
	@echo "make setup                                  create the venv and install rope editable"
	@echo "make test                                   run the test suite"
	@echo "make test-file FILE=<path>                  run one test file"
	@echo "make check                                  run the pre-commit checks"
	@echo "make fmt                                    run black and isort"
	@echo "make build                                  build the package and check the artifact"
	@echo "make artifact-check                         check the built package artifact"
	@echo "make changelog-add N=<issue/PR> [TEXT=...]  add changelog.d/N.md"
	@echo "make changelog-preview                     show the next release section"
	@echo "make changelog                             fold entries into CHANGELOG.md"
	@echo "make docs                                  build the HTML documentation"
	@echo "make release                               changelog + docs"

changelog-add:
	@$(CHANGELOG) add "$$N" "$$TEXT"

changelog-preview:
	@$(CHANGELOG) preview

changelog: CHANGELOG.md

# Collecting removes the entries, so any entry left means
# CHANGELOG.md is out of date, whatever the timestamps say.
CHANGELOG.md: $(ENTRIES) $(ENTRIES:%=FORCE)
	@$(CHANGELOG) collect

FORCE:

docs: export SPHINXBUILD ?= "$(PYTHON)" -m sphinx
docs:
	cd docs && $(MAKE) html

release: changelog docs
