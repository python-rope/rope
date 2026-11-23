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

Please do not edit ``CHANGELOG.md`` directly. Instead, add a small
changelog fragment named after the issue or pull request number to the
``changelog.d/`` directory. Running ``bin/news 1234`` (or
``make news N=1234``) opens your ``$EDITOR`` with a template and
creates ``changelog.d/1234.md``, e.g.::

    - #1234 Fix renaming of keyword arguments when inlining a method
      whose body conflicts with names in the host scope. (@yourname)

Longer entries explaining what changed and why are welcome.

The fragments are collected into ``CHANGELOG.md`` at release time, which
avoids merge conflicts between pull requests. See
``changelog.d/README.md`` for details.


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

Rope uses `pytest`_. To run the test::

    pytest -v

Many of rope's tests are still written using
``unittest.TestCase`` style, but running the test suite using
vanilla ``unittest`` is no longer supported.

Make sure to have complete test suite passing and
add new tests for the changes you are providing with each new
submission.

All required packages for development could be installed with::

    pip install -e ".[dev]"

Typing Coverage
---------------

Rope tracks static typing coverage on pull requests using ``mypy``'s
``--lineprecision-report`` (precise non-empty lines, primary metric) and
``--linecount-report`` (annotated functions, secondary metric), comparing the
PR against its base commit:

* **Below 50% precise-line coverage:** the check is strictly informational. It
  posts and updates a summary comment on the pull request showing the coverage
  change and per-module breakdown, and always passes.
* **At or above 50% precise-line coverage:** a drop of more than **5 percentage
  points** fails the check unless a maintainer explicitly approves the
  regression by applying the ``allow-typing-regression`` label to the pull
  request.

You can run the same comparison locally against two checkouts::

    python3 bin/typing-coverage.py --base-dir /path/to/base --pr-dir .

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
