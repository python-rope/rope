from pathlib import Path
from textwrap import dedent

import pytest

from rope.contrib.codeassist import code_assist
from ropetest import testutils


@pytest.mark.parametrize(
    "docstring",
    [
        "returns-type: threading.Thread",
        ":rtype: threading.Thread",
    ],
)
def test_custom_return_provider_and_default_fallback(monkeypatch, docstring):
    examples = Path(__file__).resolve().parents[1] / "docs" / "examples"
    monkeypatch.syspath_prepend(str(examples))
    project = testutils.sample_project(
        type_hinting_factory="custom_type_hinting.factory"
    )
    try:
        code = dedent(f'''\
            def get_worker():
                """{docstring}"""
                pass

            get_worker().is_a''')
        proposals = code_assist(project, code, len(code))
        assert any(result.name == "is_alive" for result in proposals)
    finally:
        testutils.remove_project(project)
