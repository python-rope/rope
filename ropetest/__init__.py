import os

_TOP_LEVEL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def package_load_tests(package_file):
    """Return a ``load_tests()`` for the package of *package_file*.

    It makes ``python3 -m unittest <package>`` run all the tests of
    the package (and of its sub-packages), and plain
    ``python3 -m unittest`` from the top of the source tree run the
    whole test suite. rope's test modules are called ``*test.py``,
    which unittest's default discovery pattern ``test*.py`` would not
    find.

    Use it in a package's ``__init__.py`` as::

        load_tests = package_load_tests(__file__)
    """
    package_dir = os.path.dirname(os.path.abspath(package_file))

    def load_tests(loader, standard_tests, pattern):
        if pattern is None or pattern == "test*.py":
            pattern = "*test.py"
        standard_tests.addTests(
            loader.discover(
                start_dir=package_dir,
                pattern=pattern,
                top_level_dir=_TOP_LEVEL_DIR,
            )
        )
        return standard_tests

    return load_tests


load_tests = package_load_tests(__file__)
