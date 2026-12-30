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


Writing a pluggable type-hinting provider
=========================================

When Rope cannot infer an object's type from the source or recorded calls, it
can consult type hints. A project can provide additional hints without
replacing Rope's object inference or changing the code being analysed.

A type-hinting factory implements
``rope.base.oi.type_hinting.interfaces.ITypeHintingFactory``. Its
``make_param_provider()``, ``make_return_provider()`` and
``make_assignment_provider()`` methods return callables with different inputs:

* A parameter provider accepts a ``PyFunction`` and a parameter name.
* A return provider accepts a ``PyFunction``.
* An assignment provider accepts an ``AssignedName``.

Providers return a Rope type object, not a native Python type or instance.
Return ``None`` when your provider cannot supply a type. A resolver such as
the default factory's ``make_resolver()`` result turns a textual type hint
into a Rope object in the context of the function or class being analysed.

For example, to recognise a custom ``returns-type:`` docstring convention,
put the following in an importable module named ``custom_type_hinting.py``:

.. literalinclude:: examples/custom_type_hinting.py
   :language: python

The custom provider runs first in this composite. If it returns ``None``,
the original return provider is tried next. Wrapping the custom provider in
``inheritance.ReturnProvider`` makes it also look at the overridden methods in
superclasses, as the default providers do. The default parameter and
assignment providers are unchanged.

Then configure each project with the dotted name of the factory instance::

    from rope.base.project import Project

    project = Project(
        "/path/to/project",
        type_hinting_factory="custom_type_hinting.factory",
    )

Alternatively, set the same preference in your ``.ropeproject/config.py``
``set_prefs(prefs)`` function::

    prefs["type_hinting_factory"] = "custom_type_hinting.factory"

Rope imports this module in its own Python process, so it must be installed
or otherwise importable there (adding a file only to the analysed project
does not make it importable).

Rope can now infer the return type of this function, even though its body
does not reveal the type::

    def get_worker():
        """returns-type: threading.Thread"""
        pass

Calling code that uses ``get_worker().is_a`` can receive the
``is_alive`` completion from ``threading.Thread``. Existing docstrings
such as ``:rtype: threading.Thread`` still work through the default
provider. Restore the default factory preference to disable the extension.
