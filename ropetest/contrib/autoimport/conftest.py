import importlib.machinery
import pathlib
import sys

import pytest

from ropetest import testutils


@pytest.fixture
def mod1(project):
    mod1 = testutils.create_module(project, "mod1")
    return mod1


@pytest.fixture
def mod1_path(mod1):
    return pathlib.Path(mod1.real_path)


@pytest.fixture
def typing_path():
    import typing

    return pathlib.Path(typing.__file__)


@pytest.fixture
def example_external_package_module_path(
    session_venv,
    external_fixturepkg,
    session_venv_site_packages,
):
    return session_venv_site_packages / "external_fixturepkg/mod1.py"


@pytest.fixture
def example_external_package_path(
    session_venv,
    external_fixturepkg,
    session_venv_site_packages,
):
    return session_venv_site_packages / "external_fixturepkg"


@pytest.fixture
def compiled_lib(tmp_path):
    """Return a stdlib extension module file that is not a builtin.

    get_package_tuple classifies a path, so the file only has to carry an
    extension-module name. Interpreters disagree on which stdlib modules are
    shared libraries and which they also list as builtins, so the module is
    elected from the stdlib names that are not builtins instead of from the
    running interpreter's lib-dynload.
    """
    name = min(set(sys.stdlib_module_names) - set(sys.builtin_module_names))
    suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
    path = tmp_path / f"{name}{suffix}"
    path.touch()
    return name, path
