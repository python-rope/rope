"""Tests for autoimport utility functions"""

import pathlib
import typing
from pathlib import Path

from rope.contrib.autoimport import utils
from rope.contrib.autoimport.defs import Package, PackageType, Source
from ropetest import testutils

TYPING_PATH = pathlib.Path(typing.__file__)


class UtilsTest(testutils.ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.create_standard_layout()
        self.mod1_path = Path(self.mod1.real_path)

    def test_get_package_source(self):
        self.assertEqual(
            Source.PROJECT, utils.get_package_source(self.mod1_path, self.project, "")
        )

    def test_get_package_source_not_project(self):
        self.assertEqual(
            Source.UNKNOWN, utils.get_package_source(self.mod1_path, None, "")
        )

    def test_get_package_source_project_sibling(self):
        project = self.project
        # The project path is a string prefix of the sibling path, but not
        # its ancestor.
        not_existing = Path(project.address + "-other") / "module.py"
        self.assertEqual(
            Source.UNKNOWN, utils.get_package_source(not_existing, project, "module")
        )

        sibling = project.root.pathlib.with_name(project.root.pathlib.name + "-other")
        sibling.mkdir()
        self.addCleanup(testutils.remove_recursively, sibling)
        module = sibling / "outside.py"
        module.touch()
        self.assertEqual(
            Source.UNKNOWN, utils.get_package_source(module, project, "outside")
        )
        escaped = project.root.pathlib / ".." / sibling.name / module.name
        self.assertEqual(
            Source.UNKNOWN, utils.get_package_source(escaped, project, "outside")
        )

    def test_get_package_source_site_packages(self):
        # external_fixturepkg is not part of the standard library but lives
        # in a site-packages directory, so it is a Source.SITE_PACKAGE
        path = testutils.external_site_packages() / "external_fixturepkg"
        self.assertEqual(
            Source.SITE_PACKAGE, utils.get_package_source(path, None, "mod1")
        )

    def test_get_package_source_typing(self):
        self.assertEqual(
            Source.STANDARD, utils.get_package_source(TYPING_PATH, None, "typing")
        )

    def test_get_modname_project_no_add(self):
        self.assertEqual(
            "mod1",
            utils.get_modname_from_path(self.mod1_path, self.project_path, False),
        )

    def test_get_modname_single_file(self):
        self.assertEqual(
            "typing", utils.get_modname_from_path(TYPING_PATH, TYPING_PATH)
        )

    def test_get_modname_folder(self):
        package_path = testutils.external_site_packages() / "external_fixturepkg"
        modname = utils.get_modname_from_path(package_path / "mod1.py", package_path)
        self.assertEqual("external_fixturepkg.mod1", modname)

    def test_get_package_tuple_sample(self):
        self.assertEqual(
            Package(
                "sample_project", Source.UNKNOWN, self.project_path, PackageType.STANDARD
            ),
            utils.get_package_tuple(self.project_path),
        )

    def test_get_package_tuple_typing(self):
        self.assertEqual(
            Package("typing", Source.STANDARD, TYPING_PATH, PackageType.SINGLE_FILE),
            utils.get_package_tuple(TYPING_PATH),
        )

    def test_get_package_tuple_compiled(self):
        import _sqlite3

        lib_name, lib_path = "_sqlite3", pathlib.Path(_sqlite3.__file__)
        self.assertEqual(
            Package(lib_name, Source.STANDARD, lib_path, PackageType.COMPILED),
            utils.get_package_tuple(lib_path),
        )

    def test_get_files(self):
        root: Package = utils.get_package_tuple(self.project.root.pathlib)
        paths = [
            m.filepath.relative_to(self.project.root.pathlib)
            for m in utils.get_files(root)
        ]
        self.assertEqual(
            {
                Path("mod1.py"),
                Path("pkg1/__init__.py"),
                Path("pkg1/mod2.py"),
            },
            set(paths),
        )
