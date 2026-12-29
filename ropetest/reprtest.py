import unittest
from textwrap import dedent
from unittest.mock import MagicMock

from rope.base import libutils, pyobjectsdef, resources
from rope.base.project import Project
from rope.contrib import findit
from rope.contrib.autoimport import models
from rope.refactor import occurrences
from rope.refactor.importutils import importinfo
from ropetest import testutils


class ReprTest(testutils.ProjectTestCase):
    def _create_mod1(self):
        testutils.create_package(self.project, "pkg1")
        return testutils.create_module(self.project, "pkg1.mod1")

    def assertReprStartsWith(self, prefix, obj):
        self.assertEqual(prefix, repr(obj)[: len(prefix)])

    def test_repr_file(self):
        obj = self.project.get_file("test/file.py")
        self.assertIsInstance(obj, resources.File)
        self.assertReprStartsWith(
            '<rope.base.resources.File "test/file.py" at 0x', obj
        )

    def test_repr_folder(self):
        obj = self.project.get_folder("test/folder")
        self.assertIsInstance(obj, resources.Folder)
        self.assertReprStartsWith(
            '<rope.base.resources.Folder "test/folder" at 0x', obj
        )

    def test_repr_pyobjectsdef_pymodule(self):
        self._create_mod1()
        obj = self.project.get_module("pkg1.mod1")
        self.assertIsInstance(obj, pyobjectsdef.PyModule)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyModule "pkg1.mod1" at 0x', obj
        )

    def test_repr_pyobjectsdef_pymodule_without_associated_resource(self):
        obj = pyobjectsdef.PyModule(self.project.pycore, "a = 1")
        self.assertIsInstance(obj, pyobjectsdef.PyModule)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyModule "" at 0x', obj
        )

    def test_repr_pyobjectsdef_pypackage(self):
        self._create_mod1()
        obj = self.project.get_module("pkg1")
        self.assertIsInstance(obj, pyobjectsdef.PyPackage)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyPackage "pkg1" at 0x', obj
        )

    def test_repr_pyobjectsdef_pypackage_without_associated_resource(self):
        obj = pyobjectsdef.PyPackage(self.project.pycore)
        self.assertIsInstance(obj, pyobjectsdef.PyPackage)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyPackage "" at 0x', obj
        )

    def test_repr_pyobjectsdef_pyfunction(self):
        mod1 = self._create_mod1()
        code = """def func(arg): pass"""
        mod = libutils.get_string_module(self.project, code, mod1)
        obj = mod.get_attribute("func").pyobject
        self.assertIsInstance(obj, pyobjectsdef.PyFunction)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyFunction "pkg1.mod1::func" at 0x', obj
        )

    def test_repr_pyobjectsdef_pyfunction_without_associated_resource(self):
        code = """def func(arg): pass"""
        mod = libutils.get_string_module(self.project, code)
        obj = mod.get_attribute("func").pyobject
        self.assertIsInstance(obj, pyobjectsdef.PyFunction)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyFunction "::func" at 0x', obj
        )

    def test_repr_pyobjectsdef_pyclass(self):
        mod1 = self._create_mod1()
        code = """class MyClass: pass"""
        mod = libutils.get_string_module(self.project, code, mod1)
        obj = mod.get_attribute("MyClass").pyobject
        self.assertIsInstance(obj, pyobjectsdef.PyClass)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyClass "pkg1.mod1::MyClass" at 0x', obj
        )

    def test_repr_pyobjectsdef_pyclass_without_associated_resource(self):
        code = """class MyClass: pass"""
        mod = libutils.get_string_module(self.project, code)
        obj = mod.get_attribute("MyClass").pyobject
        self.assertIsInstance(obj, pyobjectsdef.PyClass)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyClass "::MyClass" at 0x', obj
        )

    def test_repr_pyobjectsdef_pycomprehension(self):
        mod1 = self._create_mod1()
        code = """[a for a in b]"""
        mod = libutils.get_string_module(self.project, code, mod1)
        mod._create_structural_attributes()
        self.assertEqual(1, len(mod.defineds))
        obj = mod.defineds[0]
        self.assertIsInstance(obj, pyobjectsdef.PyComprehension)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyComprehension "pkg1.mod1::<comprehension>" at 0x',
            obj,
        )

    def test_repr_pyobjectsdef_pycomprehension_without_associated_resource(self):
        code = """[a for a in b]"""
        mod = libutils.get_string_module(self.project, code)
        mod._create_structural_attributes()
        self.assertEqual(1, len(mod.defineds))
        obj = mod.defineds[0]
        self.assertIsInstance(obj, pyobjectsdef.PyComprehension)
        self.assertReprStartsWith(
            '<rope.base.pyobjectsdef.PyComprehension "::<comprehension>" at 0x', obj
        )

    def test_repr_findit_location(self):
        mod1 = self._create_mod1()
        code = dedent("""\
            a = 10
            b = 20
            c = 30
        """)
        mod1.write(code)

        occurrence = MagicMock(
            occurrences.Occurrence,
            resource=self.project.get_resource("pkg1/mod1.py"),
            lineno=2,
        )
        occurrence.get_word_range.return_value = (11, 13)
        occurrence.is_unsure.return_value = True

        obj = findit.Location(occurrence=occurrence)

        self.assertReprStartsWith(
            '<rope.contrib.findit.Location "pkg1/mod1.py:2 (11-13)" at 0x', obj
        )


class ReprWithoutProjectTest(unittest.TestCase):
    def test_repr_project(self):
        folder = testutils.make_tmp_dir(self).resolve()
        obj = Project(folder)
        self.addCleanup(obj.close)
        self.assertIsInstance(obj, Project)
        self.assertEqual(f'<rope.base.project.Project "{folder}">', repr(obj))

    def test_autoimport_models_query(self):
        expected_repr = '''Query("names WHERE module LIKE (?)", columns=['name', 'module', 'package', 'source', 'type'])'''
        obj = models.Name.search_module_like
        self.assertIsInstance(obj, models.Query)
        self.assertEqual(expected_repr, repr(obj))

    def test_autoimport_models_finalquery(self):
        expected_repr = '''FinalQuery("DELETE FROM packages WHERE package = ?")'''
        obj = models.Package.delete_by_package_name
        self.assertIsInstance(obj, models.FinalQuery)
        self.assertEqual(expected_repr, repr(obj))

    def test_repr_normal_import(self):
        obj = importinfo.NormalImport([("abc", None), ("ghi", "jkl")])
        expected_repr = '<NormalImport "import abc, ghi as jkl">'
        self.assertIsInstance(obj, importinfo.NormalImport)
        self.assertEqual(expected_repr, repr(obj))

    def test_repr_from_import(self):
        obj = importinfo.FromImport("pkg1.pkg2", 0, [("abc", None), ("ghi", "jkl")])
        expected_repr = '<FromImport "from pkg1.pkg2 import abc, ghi as jkl">'
        self.assertIsInstance(obj, importinfo.FromImport)
        self.assertEqual(expected_repr, repr(obj))

    def test_repr_from_import_with_level(self):
        obj = importinfo.FromImport("pkg1.pkg2", 3, [("abc", None), ("ghi", "jkl")])
        expected_repr = '<FromImport "from ...pkg1.pkg2 import abc, ghi as jkl">'
        self.assertIsInstance(obj, importinfo.FromImport)
        self.assertEqual(expected_repr, repr(obj))
