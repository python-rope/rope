# Maintenance tasks for rope.
#
# Changelog entries live as individual fragments in changelog.d/
# (one file per PR, see changelog.d/README.md) and are only merged
# into CHANGELOG.md at release time, so that pull requests do not
# keep conflicting on the top of CHANGELOG.md. The real work is done
# by bin/news.py, which contributors can also run directly
# (`python bin/news.py 1234`, works on Windows); this Makefile is
# only a convenience and is kept portable (GNU make, BSD make).

PYTHON ?= python3
NEWS = $(PYTHON) bin/news.py

.PHONY: help news changelog-preview changelog docs release

help:
	@echo "make news N=<issue/PR>     write a changelog fragment in \$$EDITOR"
	@echo "                           (or python bin/news.py <issue/PR>)"
	@echo "make changelog-preview     show the pending changelog entries"
	@echo "make changelog             fold fragments into CHANGELOG.md"
	@echo "make docs                  build the HTML documentation"
	@echo "make release               changelog + docs"

news:
	@$(NEWS) add "$$N" "$$TEXT"

changelog-preview:
	@$(NEWS) preview

changelog:
	@$(NEWS) collect

docs:
	cd docs && $(MAKE) html

release: changelog docs
