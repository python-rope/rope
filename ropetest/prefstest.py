import warnings

import pytest

from rope.base import prefs
from rope.base.exceptions import InvalidPreferenceKey


def test_get_pref(project):
    assert project.prefs["automatic_soa"] is False
    assert project.prefs.automatic_soa is False


def test_get_nonexistent_pref(project):
    assert project.prefs["nonexistent_pref"] is None
    sentinel = object()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert project.prefs.get("nonexistent_pref", sentinel) is sentinel
    assert not hasattr(project.prefs, "nonexistent_pref")


def test_set_pref_setitem(project):
    assert project.prefs["automatic_soa"] is False
    assert project.prefs.automatic_soa is False

    project.prefs["automatic_soa"] = True

    assert project.prefs["automatic_soa"] is True
    assert project.prefs.automatic_soa is True


def test_set_nonexistent_pref(project):
    assert project.prefs["nonexistent_pref"] is None

    with pytest.warns(
        RuntimeWarning,
        match="Invalid pref key <nonexistent_pref>",
    ):
        project.prefs["nonexistent_pref"] = True

    assert project.prefs["nonexistent_pref"] is True
    assert project.prefs.nonexistent_pref is True


def test_add_pref(project):
    assert project.prefs.python_files == ["*.py"]

    project.prefs.add("python_files", "*.xxx")

    assert project.prefs.python_files == ["*.py", "*.xxx"]


def test_add_optional_list(project):
    project.prefs["dependencies"] is None

    test_data = ("test", "data")
    project.prefs.add("dependencies", test_data)

    assert project.prefs["dependencies"] == [test_data]


def test_add_nonexistent_pref(project):
    with pytest.raises(
        AttributeError,
        match="'Prefs' object has no attribute 'nonexistent_pref'",
    ):
        project.prefs.add("nonexistent_pref", "*.xxx")


def test_get_subpref(project):
    assert project.prefs["imports.preferred_import_style"] == "default"
    assert project.prefs.imports.preferred_import_style == "default"


def test_get_subpref_invalid_prefix(project):
    assert project.prefs["invalid_prefix.preferred_import_style"] is None
    sentinel = object()
    assert project.prefs.get("invalid_prefix.preferred_import_style", sentinel) is sentinel


def test_set_subpref(project):
    assert project.prefs["imports.preferred_import_style"] == "default"
    assert project.prefs.imports.preferred_import_style == "default"

    project.prefs["imports.preferred_import_style"] = "from-module"

    assert project.prefs["imports.preferred_import_style"] == "from-module"
    assert project.prefs.imports.preferred_import_style == "from-module"


def test_set_subpref_invalid_prefix(project):
    with pytest.warns(
        RuntimeWarning,
        match="Invalid pref key <invalid_prefix.nonexistent_pref>",
    ):
        project.prefs["invalid_prefix.nonexistent_pref"] = True

    assert not hasattr(project.prefs, 'invalid_prefix')
    assert not hasattr(project.prefs, 'nonexistent_pref')


def test_set_subpref_nonexistent_pref(project):
    assert project.prefs["autoimport.nonexistent_pref"] is None

    with pytest.warns(
        RuntimeWarning,
        match="Invalid pref key <autoimport.nonexistent_pref>",
    ):
        project.prefs["autoimport.nonexistent_pref"] = True

    assert not hasattr(project.prefs, 'nonexistent_pref')
    assert project.prefs["autoimport.nonexistent_pref"] is True


def test_add_subpref(project):
    test_data = ("test", "data")
    assert test_data not in project.prefs.autoimport.aliases

    project.prefs.add("autoimport.aliases", test_data)

    assert test_data in project.prefs.autoimport.aliases


def test_add_subpref_nonexistent_pref(project):
    test_data = ("test", "data")
    with pytest.raises(
        AttributeError,
        match="'AutoimportPrefs' object has no attribute 'nonexistent_pref'",
    ):
        project.prefs.add("autoimport.nonexistent_pref", test_data)


def test_add_subpref_invalid_prefix(project):
    test_data = ("test", "data")

    with pytest.raises(InvalidPreferenceKey):
        project.prefs.add("invalid_prefix.nonexistent_pref", test_data)

    assert not hasattr(project.prefs, 'invalid_prefix')
    assert not hasattr(project.prefs, 'nonexistent_pref')


@pytest.mark.xfail(reason="currently there's no subpref with type of Optional[List]")
def test_add_subpref_optional_list(project):
    project.prefs["autoimport.some_list"] is None

    test_data = ("test", "data")
    project.prefs.add("autoimport.some_list", test_data)

    assert project.prefs["autoimport.some_list"] == [test_data]


class TestInvalidKeySyntax:
    def test_set_malformed_key(self, project):
        with pytest.warns(
            RuntimeWarning,
            match=r"Invalid pref key <aa\+xx>",
        ), pytest.raises(
            prefs.InvalidPreferenceKey,
        ):
            project.prefs.add("aa+xx", "test")

    def test_get_missing_prefix(self, project):
        assert project.prefs.automatic_soa is False
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <.automatic_soa>",
        ):
            assert project.prefs[".automatic_soa"] is None
        assert project.prefs.automatic_soa is False

    def test_get_missing_subpref(self, project):
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <imports.>",
        ):
            assert project.prefs["imports."] is None
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)

    def test_set_missing_prefix(self, project):
        assert project.prefs.automatic_soa is False
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <.automatic_soa>",
        ):
            project.prefs[".automatic_soa"] = None
        assert project.prefs.automatic_soa is False

    def test_set_missing_subpref(self, project):
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <imports.>",
        ):
            project.prefs["imports."] = None
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)

    def test_add_missing_prefix(self, project):
        assert project.prefs.dependencies is None
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <.dependencies>",
        ), pytest.raises(
            prefs.InvalidPreferenceKey,
        ):
            project.prefs.add(".dependencies", "xyz")
        assert project.prefs.dependencies is None

    def test_add_missing_subpref(self, project):
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)
        with pytest.warns(
            RuntimeWarning,
            match="Invalid pref key <imports.>",
        ), pytest.raises(
            prefs.InvalidPreferenceKey,
        ):
            project.prefs.add("imports.", "xyz")
        assert isinstance(project.prefs.imports, prefs.ImportPrefs)
