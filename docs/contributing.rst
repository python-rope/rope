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

Rope uses GitHub_. The repository exists at
`python-rope/rope`_.

Setting up for local development
================================

#. Clone repository: ``git clone https://github.com/python-rope/rope.git``
#. Create a virtualenv: ``python -m venv rope-venv``
#. Activate the virtualenv
#. Install the project into the venv: ``pip install -e '.[doc,dev]'``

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

Rope's test suite uses only the standard library's ``unittest``, so it
runs with nothing but Python and rope installed::

    pip install -e .
    python3 -m unittest -v ropetest

or simply ``python3 -m unittest`` from the top of the source tree.  A
single module, class or test can be selected in the usual way, e.g.
``python3 -m unittest -v ropetest.contrib.autoimporttest``.

`pytest`_ is optional; it runs the same tests (and is what the CI uses
for the coverage report)::

    pytest -v

New tests must keep working with plain ``unittest`` and without pytest
installed, so write them as ``unittest.TestCase`` methods and do not
use pytest-only features: no fixtures (including ``tmp_path``,
``caplog``, ``capsys`` and ``monkeypatch``), no
``pytest.mark.parametrize`` or other markers, no ``pytest.raises``, no
module-level ``test_*`` functions and no test classes that do not
inherit from ``unittest.TestCase``.  Use ``setUp``/``addCleanup``,
``self.subTest()``, ``assertRaises``/``assertRaisesRegex``,
``assertLogs``, ``unittest.mock`` and ``unittest.skipIf`` instead.
``ropetest/testutils.py`` provides helpers for the common cases
(``ProjectTestCase`` for a fresh sample project, ``make_tmp_dir()``
for a temporary directory, ...).

Make sure to have complete test suite passing and
add new tests for the changes you are providing with each new
submission.

All required packages for development could be installed with::

    pip install -e ".[dev]"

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
