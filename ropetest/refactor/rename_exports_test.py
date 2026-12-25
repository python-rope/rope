from textwrap import dedent

import pytest

from rope.base.project import Project
from rope.refactor.rename import Rename


@pytest.fixture
def project(tmp_path):
    project = Project(tmp_path, ropefolder=None)
    yield project
    project.close()


def _write(project, name, code):
    module = project.root.create_file(name)
    module.write(dedent(code))
    return module


def _rename(project, module, old, new, **options):
    offset = module.read().index(old)
    project.do(Rename(project, module, offset).get_changes(new, **options))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('__all__ = ["Old"]', '__all__ = ["New"]'),
        ("__all__ = ('Old', 'Other')", "__all__ = ('New', 'Other')"),
        ('__all__: list = ["Old"]', '__all__: list = ["New"]'),
        ('__all__ = ["Other"] + ["Old"]', '__all__ = ["Other"] + ["New"]'),
        ('__all__ = []\n__all__ += ["Old"]', '__all__ = []\n__all__ += ["New"]'),
        (
            '__all__ = []\n__all__.append("Old")',
            '__all__ = []\n__all__.append("New")',
        ),
        (
            '__all__ = []\nif Other:\n    __all__.extend(["Old"])',
            '__all__ = []\nif Other:\n    __all__.extend(["New"])',
        ),
        ('__all__ = ["O" "ther"]', '__all__ = ["O" "ther"]'),
        ('__all__ = ["Older", "Old.x"]', '__all__ = ["Older", "Old.x"]'),
        ('__all__ = ["O"\n "ld"]', '__all__ = ["New"]'),
        ("""__all__ = ["O" 'ld']""", """__all__ = ["O" 'ld']"""),
        ('__all__ = ["O"  # c\n "ld"]', '__all__ = ["O"  # c\n "ld"]'),
        ('__all__ = [r"Old", "\\x4fld"]', '__all__ = [r"New", "New"]'),
        ('__all__ = "Old"', '__all__ = "Old"'),
        ('__all__ = [["Old"]]', '__all__ = [["Old"]]'),
        ('__all__ = []\n__all__.extend("Old")', '__all__ = []\n__all__.extend("Old")'),
        (
            '__all__ = []\n__all__.append(["Old"])',
            '__all__ = []\n__all__.append(["Old"])',
        ),
        ('names = ["Old"]', 'names = ["Old"]'),
        ('text = "Old"', 'text = "Old"'),
        (
            'def build():\n    __all__ = ["Old"]',
            'def build():\n    __all__ = ["Old"]',
        ),
    ],
)
def test_a_rename_changes_the_entries_of_all_only(project, before, after):
    source = "class Old:\n    pass\n\n\nclass Other:\n    pass\n\n\n{}\n"
    module = _write(project, "mod.py", source.format(before))
    _rename(project, module, "Old", "New")
    assert module.read() == source.replace("Old", "New").format(after)


def test_entries_before_the_definition_are_renamed(project):
    module = _write(project, "mod.py", '__all__ = ["Old"]\n\n\nclass Old:\n    pass\n')
    offset = module.read().index("class Old") + len("class ")
    project.do(Rename(project, module, offset).get_changes("New"))
    assert module.read() == '__all__ = ["New"]\n\n\nclass New:\n    pass\n'


def test_the_exports_of_an_importing_module_follow_its_import(project):
    owner = _write(project, "owner.py", "class Old:\n    pass\n")
    same = _write(project, "same.py", 'from owner import Old\n__all__ = ["Old"]\n')
    alias = _write(
        project, "alias.py", 'from owner import Old as Public\n__all__ = ["Public"]\n'
    )
    other = _write(project, "other.py", 'Old = 1\n__all__ = ["Old"]\n')
    _rename(project, owner, "Old", "New")
    assert same.read() == 'from owner import New\n__all__ = ["New"]\n'
    assert alias.read() == (
        'from owner import New as Public\n__all__ = ["Public"]\n'
    )
    assert other.read() == 'Old = 1\n__all__ = ["Old"]\n'


def test_an_alias_that_keeps_the_old_name_keeps_its_export(project):
    owner = _write(project, "owner.py", "class Provider:\n    pass\n")
    reader = _write(
        project, "reader.py", 'from owner import Provider as Old\n__all__ = ["Old"]\n'
    )
    _rename(project, owner, "Provider", "New")
    assert reader.read() == 'from owner import New as Old\n__all__ = ["Old"]\n'


def test_the_exports_of_a_package_follow_a_renamed_submodule(project):
    package = project.root.create_folder("pkg")
    init = package.create_file("__init__.py")
    init.write('from . import old\n__all__ = ["old"]\n')
    package.create_file("old.py").write("value = 1\n")
    offset = init.read().index("old")
    project.do(Rename(project, init, offset).get_changes("new"))
    assert init.read() == 'from . import new\n__all__ = ["new"]\n'


@pytest.mark.parametrize("binding", ["", "from .old import value\n", "import pkg.old\n"])
def test_a_package_entry_follows_its_submodule_without_a_binding(project, binding):
    package = project.root.create_folder("pkg")
    init = package.create_file("__init__.py")
    init.write(f'{binding}__all__ = ["old"]\n')
    module = package.create_file("old.py")
    module.write("value = 1\n")
    project.do(Rename(project, module).get_changes("new"))
    assert init.read() == f'{binding.replace("old", "new")}__all__ = ["new"]\n'


def test_a_package_entry_follows_a_submodule_named_like_a_builtin(project):
    package = project.root.create_folder("pkg")
    init = package.create_file("__init__.py")
    init.write('__all__ = ["input"]\n')
    module = package.create_file("input.py")
    project.do(Rename(project, module).get_changes("new"))
    assert init.read() == '__all__ = ["new"]\n'


def test_a_module_rename_keeps_an_entry_that_getattr_provides(project):
    package = project.root.create_folder("pkg")
    init = package.create_file("__init__.py")
    code = """__all__ = ["solve"]
def __getattr__(name):
    from .{} import solve
    return solve
"""
    init.write(code.format("solve"))
    module = package.create_file("solve.py")
    module.write("def solve():\n    pass\n")
    project.do(Rename(project, module).get_changes("new"))
    assert init.read() == code.format("new")


def test_a_split_entry_of_another_object_does_not_stop_a_rename(project):
    owner = _write(project, "owner.py", "class Old:\n    pass\n")
    code = """Old = 1\n__all__ = ["O" 'ld']\n"""
    other = _write(project, "other.py", code)
    _rename(project, owner, "Old", "New")
    assert owner.read() == "class New:\n    pass\n"
    assert other.read() == code


def test_docs_do_not_rename_an_entry_twice(project):
    module = _write(
        project, "mod.py", 'class Old:\n    pass\n\n\n__all__ = ["Old"]\n'
    )
    _rename(project, module, "Old", "New", docs=True)
    assert module.read() == 'class New:\n    pass\n\n\n__all__ = ["New"]\n'
