import sqlite3
import unittest
from contextlib import closing

from rope.contrib.autoimport import models


class QueryTest(unittest.TestCase):
    def test_select_non_existent_column(self):
        expected_msg = """Unknown column names passed: {['"]doesnotexist['"]}"""
        with self.assertRaisesRegex(ValueError, expected_msg):
            models.Name.objects.select("doesnotexist")._query


class ModelTest(unittest.TestCase):
    def test_create_table(self):
        for model_class in (models.Name, models.Package, models.Metadata, models.Alias):
            with self.subTest(model=model_class.__name__):
                with closing(sqlite3.connect(":memory:")) as empty_db:
                    model_class.create_table(empty_db)
                    tables = empty_db.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                self.assertEqual([(model_class.table_name,)], tables)

    def test_generated_sql(self):
        cases = [
            (
                "Name.objects",
                models.Name.objects.select_star()._query,
                "SELECT * FROM names",
            ),
            (
                "Name.search_submodule_like",
                models.Name.search_submodule_like.select_star()._query,
                'SELECT * FROM names WHERE module LIKE ("%." || ?)',
            ),
            (
                "Name.search_module_like",
                models.Name.search_module_like.select_star()._query,
                "SELECT * FROM names WHERE module LIKE (?)",
            ),
            (
                "Name.import_assist",
                models.Name.import_assist.select_star()._query,
                "SELECT * FROM names WHERE name LIKE (? || '%')",
            ),
            (
                "Name.search_by_name_like",
                models.Name.search_by_name_like.select_star()._query,
                "SELECT * FROM names WHERE name LIKE (?)",
            ),
            (
                "Name.delete_by_module_name",
                models.Name.delete_by_module_name._query,
                "DELETE FROM names WHERE module = ?",
            ),
            (
                "Package.objects",
                models.Package.objects.select_star()._query,
                "SELECT * FROM packages",
            ),
            (
                "Package.delete_by_package_name",
                models.Package.delete_by_package_name._query,
                "DELETE FROM packages WHERE package = ?",
            ),
        ]
        for label, query, expected in cases:
            with self.subTest(query=label):
                self.assertEqual(expected, query)
