======================
 Contributing to Rope
======================


Getting Involved!
=================

Rope's main goal is being a good refactoring tool for python.  It also
provides some IDE helpers.  If you would like to contribute, you're
welcome to!


How to Help Rope?
=================

Rope's development happens in  `python-rope's Github`_.

Use `python-rope's Github Issue Tracker`_ to discuss development-related issues:

* Send bug reports and request features
* Submit patches for bugs or new features

Use `python-rope's Github Discussion`_ for other discussions, such as:

* Help using rope
* Help integrating rope with text editors/tools
* Discuss your ideas
* Engage with the rope community

.. _`python-rope's Github`: https://github.com/python-rope/rope
.. _`python-rope's Github Issue Tracker`: https://github.com/python-rope/rope/issues
.. _`python-rope's Github Discussion`: https://github.com/python-rope/rope/discussions


Wish List
=========

You are welcome to make pull requests in `python-rope's Github Issue Tracker`_.

Here is a list of suggestions.

Issues
------

If this is your first time contributing in rope and you don't know where to start,
tickets labeled `good first issue`_ is a good place start.

The `unresolved issues list`_ in Github is the latest todo list.

There is also a rather outdated list in :ref:`dev/issues:Rope Issues`. There
is a section called "unresolved issues"; it contains almost every kind
of task.  This file will need some cleanup, thoughts, and discussions.

Pickup whichever you are most interested in.  If you have ideas or questions
about them, don't hesitate to create a Github ticket for it.

.. _`good first issue`: https://github.com/python-rope/rope/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22
.. _`unresolved issues list`: https://github.com/python-rope/rope/issues

Write Text Editors or IDE plugins for Rope
------------------------------------------

See pylsp-rope_, ropemacs_, ropevim_, eric4_.

.. _pylsp-rope: https://github.com/python-rope/pylsp-rope/
.. _ropemacs: https://github.com/python-rope/ropemacs/
.. _ropevim: https://github.com/python-rope/ropevim/
.. _eric4: http://eric-ide.python-projects.org/


Rope Structure
==============

Rope package structure:

* `rope.base`: the base part of rope
* `rope.refactor`: refactorings and tools used in them
* `rope.contrib`: IDE helpers

Have a look at ``__init__.py`` of these packages or
:ref:`library:Using Rope As A Library` for more information.

There's also some really good `tour of Rope's codebase`_
by Austin Bingham (author of `Traad`_).
The first 10 minutes of the video talked about Rope in general, the rest are
more specific to Traad.

.. _tour of Rope's codebase: https://youtu.be/NvV5OrVk24c
.. _traad: https://github.com/abingham/traad/

Source Repository
=================

Rope uses GitHub_. The upstream repository is `python-rope/rope`_.
This guide's fork automation is maintained in `marlon-costa-dc/rope`_.

.. _`marlon-costa-dc/rope`: https://github.com/marlon-costa-dc/rope

Setting up for local development
================================

Clone the fork's ``dc-use`` integration branch, which contains this Makefile::

    git clone --branch dc-use https://github.com/marlon-costa-dc/rope.git
    cd rope

On a POSIX system:

#. Install Make and ``uv``.
#. Run ``make setup`` from the checkout root.

The fork's Makefile owns the physical development environment outside the
checkout. ``BOOTSTRAP_PYTHON`` selects its interpreter; its default is declared
in that Makefile. Use the same root Makefile for the checks described below.
Setup installs the project's ``doc``, ``dev`` and ``upg`` extras. An existing
environment with another interpreter is rejected before installation.

On native Windows, use Python's ``venv`` module to create a separate environment
outside the checkout, select that environment's interpreter, then run
``python -m pip install -e ".[doc,dev]"`` from the checkout root. The native
``python -m pytest`` workflow in ``.github/workflows/main.yml`` runs on Windows;
the POSIX Makefile is not its launcher. Both platforms share the ``doc`` and
``dev`` extras and test suite; POSIX setup also installs the ``upg`` tool extra.

The pull-request workflow also runs the complete POSIX Make contract in a
separate Linux job, in this order::

    make setup
    make check
    make build
    make test

The build invokes ``artifact-check``. It installs the built wheel into a fresh
environment outside the checkout, verifies the imported distribution and runs
the installed public contracts. A failed command stops the job. The existing
Python and operating-system matrix retains its own full-suite and coverage
checks; its editable installation does not substitute for this package check.
The native Make job publishes the shared UV cache for its Git ref. Black and
hook-upgrade jobs restore that cache and leave publication to the native job,
preventing concurrent attempts to reserve the same cache key.

Upgrading hook tools
--------------------

``make upg`` uses the same physical environment as setup and invokes the native
``prek update`` command. Its recipe configures the updater's relative seven-day
cooldown through ``--cooldown-days`` on every run; Prek owns the clock and tag
selection. It updates the repositories declared in ``.pre-commit-config.yaml``.
To select repositories, pass their existing URLs as the space-separated
``UPG_REPOS`` argument; each is forwarded to Prek's repeatable ``--repo`` option.
Review the generated changes, then run the normal check, build and test sequence.

Setup installs the optional ``upg`` extra alongside the existing ``doc`` and
``dev`` extras. The project's native ``[tool.uv]`` configuration applies a rolling
seven-day package cooldown to the UV resolver, including acquisition of Prek.
UV uses distribution upload times; Prek uses annotated-tag creation times or
lightweight-tag commit times. These are relative windows, not fixed dates or
manually selected pins. UV does not retroactively downgrade installed packages;
the CI's fresh physical environment proves acquisition under this configuration.
The upstream matrix keeps its existing ``dev`` extra. The shared YAML, five
hooks, ``pre_commit`` check/fmt runner and Black configuration reader are unchanged.

The Black action reads its formatter version from that same configuration using
pre-commit's public ``clientlib.load_config`` reader. It requires one Black entry
and a non-empty revision. The action's own pin identifies its runner code;
its exact ``version`` input selects the declared formatter. Its existing
``--check --diff`` mode and source selection remain unchanged.

For a PR against ``dc-use``, the ``maintenance:upg`` label requests the
``Upgrade hooks`` workflow. This maintenance scope selects pre-commit-hooks and
isort explicitly. The workflow uses read-only repository permissions, checks the
normal PR merge checkout and runs ``make setup``, ``make upg`` and ``make check``.
It publishes an ``UPG_RECEIPT`` JSON record containing the head, base and checkout
SHAs, plus the exact UTF-8 contents, Git blob IDs, mode and SHA-256 of the generated
configuration and any tracked files changed by the hooks. A failed check remains
failed; a pending byte change also fails the final Git comparison.

Review and incorporate only the exact generated bytes, verifying their blob IDs.
The next PR update repeats generation and must produce no delta. The normal
Make/package and platform-matrix checks still qualify that new revision and the
resulting integration merge. Removing the label ends the on-demand maintenance.

.. Revision 2026-11-30.3 — Marlon Costa <marlon.costa@datacosmos.com.br> — Datacosmos.

Submitting pull requests
========================

Pull requests are welcome.

Follow the instructions on GitHub_ on how to setup Git and fork the
`python-rope/rope`_ repository. Once your changes are ready, send a
`pull request`_ for review.

Every pull request should add a changelog entry, a file in
``changelog.d/`` named after the issue or pull request number. To
create it, run::

    python bin/changelog.py 1234

See ``changelog.d/README.md`` for details. Please do not edit
``CHANGELOG.md`` directly.


Programming Style
-----------------

* Follow `black codestyle`_
* Follow :PEP:`8`.
* Use four spaces for indentation.
* Include good unit-tests when appropriate.
* Rope test suite should pass after patching.
* When writing tests, use `textwrap.dedent()` for multiline source or expected code samples, even when they otherwise fit into a single line.

.. _`black codestyle`: https://github.com/psf/black

Testing
-------

Rope uses `pytest`_. On POSIX, the fork's root Makefile prepares its own physical
development environment and runs the complete suite with coverage::

    make setup
    make test

The test recipe distributes the complete inventory across the bounded worker
count declared by ``TEST_WORKERS`` in the Makefile. ``loadscope`` keeps each
class or module's tests together. Workers own their temporary projects and
fixture environments; the controller publishes the combined coverage and
persistent test cache. Automatic worker restarts are disabled, so a crashed
worker fails the invocation without rerunning its tests.

Before collection, the pytest session selects the public multiprocessing
``spawn`` context. This keeps process-based tests safe inside multithreaded
xdist workers on the supported Python versions. It does not change the SDK's
process policy or claim coverage of production's fork context. The native
recipe starts a fresh interpreter; a process that fixed its context earlier
is rejected before collection rather than having that context forcibly replaced.
Timeout limits
use the installed pytest-timeout marker directly, so worker startup cannot
replace a test body with a compatibility decorator.

The environment and test cache live outside the checkout. For a diagnostic
profile of that same invocation, pass an explicit output path whose parent
directory already exists::

    make test TEST_PROFILE=/absolute/path/to/existing-directory/test.pstats

The invocation writes the raw profile and a complete cumulative-time report at
the same path with ``.txt`` appended. The text report reads the saved raw profile.

Profiling is disabled by default and does not change test selection, coverage,
or cache configuration. The profile covers the controller's pytest module,
including worker coordination and pytest teardown; it does not cover worker
execution, other subprocess internals, or interpreter shutdown after the module
exits. Original exceptions and nonzero exits propagate unchanged. A profile
publication failure fails an otherwise successful invocation. When execution
already failed, its secondary publication traceback is printed without replacing
the original failure or changing its exception chain. An interrupted or incomplete run
remains a failed diagnostic, even when a profile was saved.

Many of rope's tests are still written using
``unittest.TestCase`` style, but running the test suite using
vanilla ``unittest`` is no longer supported.

Make sure to have complete test suite passing and
add new tests for the changes you are providing with each new
submission.

.. _GitHub: http://github.com/
.. _`python-rope/rope`: https://github.com/python-rope/rope
.. _`pull request`: https://help.github.com/articles/using-pull-requests
.. _`pytest`: https://pytest.org/


.. _gha-cache-key:

Updating gha-cache-key.txt
--------------------------

``gha-cache-key.txt`` file is used as cache-key for Github Action to cache pip
packages. Refer to `PR #650`_ to see how it works.

.. _`PR #650`: https://github.com/python-rope/rope/pull/650

To re-generate the cache key, run this command:

.. code-block:: sh

    $ pip-compile --extra dev --generate-hashes -o gha-cache-key.txt
    $ git add gha-cache-key.txt
    $ git commit
