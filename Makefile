# Maintenance tasks for rope; a thin wrapper around
# bin/changelog.py and the Sphinx documentation. Kept portable
# between GNU make and BSD make.

PYTHON ?= python3
CHANGELOG = $(PYTHON) bin/changelog.py
ENTRIES != ls changelog.d/[0-9]*.md 2>/dev/null || true

.PHONY: help changelog-add changelog-preview changelog docs release FORCE

help:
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

docs:
	cd docs && $(MAKE) html

release: changelog docs
