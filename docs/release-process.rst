Release Process
===============

Pre-Release
-----------

1. Update :ref:`gha-cache-key.txt <gha-cache-key>`:
   ``pip-compile --extra dev --generate-hashes -o gha-cache-key.txt --resolver=backtracking``

Release
-------

1. Ensure tickets assigned to Milestones are up to date
2. Close milestone
3. Increment version number in ``pyproject.toml``
4. Run ``make release``: it folds the fragments from ``changelog.d/``
   into ``CHANGELOG.md`` (``git rm``-ing the fragments) and builds the
   documentation; ``make changelog-preview`` shows the result in advance
   (without ``make``: ``python bin/news.py collect`` and
   ``python bin/news.py preview``)
5. Review ``CHANGELOG.md``, then ``git commit -a && git push``
6. Tag the release with the tag annotation containing the release information,
   ``python bin/tag-release.py``
7. Create Github Release
8. Publish release announcements to GitHub Discussions


Release Schedule
================

Rope has a release schedule once a month, usually sometime close to the 15th of
each month. However, this schedule is not a guaranteed date, if there is a
particularly urgent change or if there's not enough pull requests for the
month, there may be additional releases or the release window may be skipped.
