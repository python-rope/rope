import os


def load_tests(loader, standard_tests, pattern):
    """Make ``python3 -m unittest ropetest`` (and plain
    ``python3 -m unittest`` from the top of the source tree) run the
    whole test suite.

    rope's test modules are called ``*test.py``, which unittest's
    default discovery pattern ``test*.py`` would not find.
    """
    if pattern is None or pattern == "test*.py":
        pattern = "*test.py"
    this_dir = os.path.dirname(os.path.abspath(__file__))
    standard_tests.addTests(
        loader.discover(
            start_dir=this_dir,
            pattern=pattern,
            top_level_dir=os.path.dirname(this_dir),
        )
    )
    return standard_tests
