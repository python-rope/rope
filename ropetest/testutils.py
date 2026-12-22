"""Shared helpers for rope's test suite.

The suite is written for the standard library's :mod:`unittest`, so
it runs with nothing but Python and rope installed::

    python3 -m unittest -v ropetest

pytest is not required, but it can run the same tests as a fancier
runner (``python3 -m pytest``).  Do not use pytest-only features
(fixtures, ``pytest.mark.parametrize``, ``pytest.raises``, module
level ``test_*`` functions, ...) in the tests; use
:class:`unittest.TestCase` with ``setUp``/``addCleanup``,
``self.subTest()`` and ``assertRaises``/``assertRaisesRegex`` instead.
"""

import atexit
import logging
import os.path
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import rope.base.project
from rope.contrib import generate

RUN_TMP_DIR = tempfile.mkdtemp(prefix="ropetest-run-")
atexit.register(shutil.rmtree, RUN_TMP_DIR, ignore_errors=True)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "ropetest-package-fixtures"


def sample_project(foldername=None, **kwds):
    root = Path(tempfile.mkdtemp(prefix="project-", dir=RUN_TMP_DIR))
    root /= foldername if foldername else "sample_project"
    logging.debug("Using %s as root of the project.", root)
    # Using these prefs for faster tests
    prefs = {
        "save_objectdb": False,
        "save_history": False,
        "validate_objectdb": False,
        "automatic_soa": False,
        "ignored_resources": [".ropeproject", "*.pyc"],
        "import_dynload_stdmods": False,
    }
    prefs.update(kwds)
    project = rope.base.project.Project(root, **prefs)
    return project


create_module = generate.create_module
create_package = generate.create_package


def remove_project(project):
    project.close()
    remove_recursively(project.address)
    # Also remove the mkdtemp() parent made by sample_project(); it is
    # normally empty by now.  Anything left over is removed at exit
    # together with RUN_TMP_DIR.
    parent = Path(project.address).parent
    if parent.parent == Path(RUN_TMP_DIR):
        try:
            parent.rmdir()
        except OSError:
            pass


def remove_recursively(path):
    # windows sometimes raises exceptions instead of removing files
    if os.name == "nt" or sys.platform == "cygwin":
        for i in range(12):
            try:
                _remove_recursively(path)
            except OSError as e:
                if e.errno not in (13, 16, 32):
                    raise
                time.sleep(0.3)
            else:
                break
    else:
        _remove_recursively(path)


def _remove_recursively(path):
    if not os.path.exists(path):
        return
    if os.path.isfile(path):
        os.remove(path)
    else:
        shutil.rmtree(path)


def make_tmp_dir(testcase):
    """Return a fresh temporary directory removed after *testcase*."""
    path = Path(tempfile.mkdtemp(prefix="tmp-", dir=RUN_TMP_DIR))
    testcase.addCleanup(remove_recursively, path)
    return path


_external_site_packages = None


def external_site_packages():
    """Return a ``site-packages`` directory holding ``external_fixturepkg``.

    Rope only looks at the files on disk (and at the ``site-packages``
    component of their path), so copying the sources of the fixture
    package is enough; there is no need to build a virtual environment
    and pip-install anything.  The directory is created once per test
    run and removed at exit together with RUN_TMP_DIR.
    """
    global _external_site_packages
    if _external_site_packages is None:
        site_packages = Path(RUN_TMP_DIR) / "venv" / "site-packages"
        shutil.copytree(
            FIXTURES_DIR / "external_fixturepkg" / "src" / "external_fixturepkg",
            site_packages / "external_fixturepkg",
        )
        _external_site_packages = site_packages
    return _external_site_packages


class ProjectTestCase(unittest.TestCase):
    """A TestCase with a fresh sample project in ``self.project``.

    ``create_standard_layout()`` adds this structure::

        /mod1.py            -- self.mod1
        /pkg1/__init__.py   -- self.pkg1
        /pkg1/mod2.py       -- self.mod2
    """

    project_kwargs: dict = {}

    def setUp(self):
        super().setUp()
        self.project = self.make_project(**self.project_kwargs)
        self.project_path = Path(self.project.address)

    def make_project(self, *args, **kwargs):
        """Create another sample project, removed after the test."""
        project = sample_project(*args, **kwargs)
        self.addCleanup(remove_project, project)
        return project

    def create_standard_layout(self):
        self.mod1 = create_module(self.project, "mod1")
        self.pkg1 = create_package(self.project, "pkg1")
        self.mod2 = create_module(self.project, "mod2", self.pkg1)


def parse_version(version):
    return tuple(map(int, version.split(".")))


def only_for(version):
    """Skip the decorated test on Python older than *version*.

    *version* is a string such as ``"3.12"``.
    """
    return unittest.skipIf(
        sys.version_info < parse_version(version),
        f"This test requires Python {version} or newer.",
    )


# TEMPORARY aliases kept while the test modules are being converted;
# they will be removed together with their last users.
only_for_versions_higher = only_for


def only_for_versions_lower(version):
    """Should be used as a decorator for a unittest.TestCase test method"""
    return unittest.skipIf(
        sys.version_info > parse_version(version),
        f"This test requires version of Python lower than {version}",
    )


def skipNotPOSIX():
    return unittest.skipIf(os.name != "posix", "This test works only on POSIX")


def time_limit(timeout):
    if not any(procname in sys.argv[0] for procname in {"pytest", "py.test"}):
        # no-op when running tests without pytest
        return lambda *args, **kwargs: lambda func: func

    # do a local import so we don't import pytest when running without pytest
    import pytest

    # this prevents infinite loop/recursion from taking forever in CI
    return pytest.mark.time_limit(timeout)
