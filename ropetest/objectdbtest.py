import unittest

from rope.base.oi import memorydb, objectdb
from ropetest import testutils


class _MockValidation:
    def is_value_valid(self, value):
        return value != -1

    def is_more_valid(self, new, old):
        return new != -1

    def is_file_valid(self, path):
        return path != "invalid"

    def is_scope_valid(self, path, key):
        return path != "invalid" and key != "invalid"


class _MockFileListObserver:

    log = ""

    def added(self, path):
        self.log += "added %s " % path

    def removed(self, path):
        self.log += "removed %s " % path


class ObjectDBTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.project = testutils.sample_project()
        validation = _MockValidation()
        self.db = objectdb.ObjectDB(memorydb.MemoryDB(self.project), validation)

    def tearDown(self):
        self.db.write()
        testutils.remove_project(self.project)
        super().tearDown()

    def test_simple_per_name(self):
        self.db.add_pername("file", "key", "name", 1)
        self.assertEqual(1, self.db.get_pername("file", "key", "name"))

    def test_simple_per_name_does_not_exist(self):
        self.assertEqual(None, self.db.get_pername("file", "key", "name"))

    def test_simple_per_name_after_syncing(self):
        self.db.add_pername("file", "key", "name", 1)
        self.db.write()
        self.assertEqual(1, self.db.get_pername("file", "key", "name"))

    def test_getting_returned(self):
        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.assertEqual(3, self.db.get_returned("file", "key", (1, 2)))

    def test_getting_returned_when_does_not_match(self):
        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.assertEqual(None, self.db.get_returned("file", "key", (1, 1)))

    def test_getting_call_info(self):
        self.db.add_callinfo("file", "key", (1, 2), 3)

        call_infos = list(self.db.get_callinfos("file", "key"))
        self.assertEqual(1, len(call_infos))
        self.assertEqual((1, 2), call_infos[0].get_parameters())
        self.assertEqual(3, call_infos[0].get_returned())

    def test_invalid_per_name(self):
        self.db.add_pername("file", "key", "name", -1)
        self.assertEqual(None, self.db.get_pername("file", "key", "name"))

    def test_overwriting_per_name(self):
        self.db.add_pername("file", "key", "name", 1)
        self.db.add_pername("file", "key", "name", 2)
        self.assertEqual(2, self.db.get_pername("file", "key", "name"))

    def test_not_overwriting_with_invalid_per_name(self):
        self.db.add_pername("file", "key", "name", 1)
        self.db.add_pername("file", "key", "name", -1)
        self.assertEqual(1, self.db.get_pername("file", "key", "name"))

    def test_getting_invalid_returned(self):
        self.db.add_callinfo("file", "key", (1, 2), -1)
        self.assertEqual(None, self.db.get_returned("file", "key", (1, 2)))

    def test_not_overwriting_with_invalid_returned(self):
        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.db.add_callinfo("file", "key", (1, 2), -1)
        self.assertEqual(3, self.db.get_returned("file", "key", (1, 2)))

    def test_get_files(self):
        self.db.add_callinfo("file1", "key", (1, 2), 3)
        self.db.add_callinfo("file2", "key", (1, 2), 3)
        self.assertEqual({"file1", "file2"}, set(self.db.get_files()))

    def test_validating_files(self):
        self.db.add_callinfo("invalid", "key", (1, 2), 3)
        self.db.validate_files()
        self.assertEqual(0, len(self.db.get_files()))

    def test_validating_file_for_scopes(self):
        self.db.add_callinfo("file", "invalid", (1, 2), 3)
        self.db.validate_file("file")
        self.assertEqual(1, len(self.db.get_files()))
        self.assertEqual(0, len(list(self.db.get_callinfos("file", "invalid"))))

    def test_validating_file_moved(self):
        self.db.add_callinfo("file", "key", (1, 2), 3)

        self.db.file_moved("file", "newfile")
        self.assertEqual(1, len(self.db.get_files()))
        self.assertEqual(1, len(list(self.db.get_callinfos("newfile", "key"))))

    def test_using_file_list_observer(self):
        self.db.add_callinfo("invalid", "key", (1, 2), 3)
        observer = _MockFileListObserver()
        self.db.add_file_list_observer(observer)
        self.db.validate_files()
        self.assertEqual("removed invalid ", observer.log)

    def test_legacy_serialization(self):
        import pickle

        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.db.add_pername("file", "key", "name", 1)
        scope_info = self.db._get_scope_info("file", "key")

        pickled_data = b'\x80\x04\x95D\x00\x00\x00\x00\x00\x00\x00\x8c\x15rope.base.oi.memorydb\x94\x8c\tScopeInfo\x94\x93\x94)\x81\x94}\x94K\x01K\x02\x86\x94K\x03s}\x94\x8c\x04name\x94K\x01s\x86\x94b.'  # noqa

        self.assertEqual(scope_info.call_info, pickle.loads(pickled_data).call_info)
        self.assertEqual(scope_info.per_name, pickle.loads(pickled_data).per_name)

    def test_new_pickle_serialization(self):
        import pickle

        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.db.add_pername("file", "key", "name", 1)
        scope_info = self.db._get_scope_info("file", "key")

        serialized = pickle.dumps(scope_info)

        rehydrated_data = pickle.loads(serialized)
        self.assertEqual(scope_info.call_info, rehydrated_data.call_info)
        self.assertEqual(scope_info.per_name, rehydrated_data.per_name)

    def test_new_json_serialization(self):
        import json

        from rope.base.oi.memorydb import ScopeInfo

        self.db.add_callinfo("file", "key", (1, 2), 3)
        self.db.add_pername("file", "key", "name", 1)
        scope_info = self.db._get_scope_info("file", "key")

        data = {"inside": [scope_info], "other": scope_info, "things": [1, 2, 3]}

        def object_hook(o):
            if o.get("$") == "ScopeInfo":
                new_o = ScopeInfo.__new__(ScopeInfo)
                new_o.__setstate__(o)
                return new_o
            return o

        serialized = json.dumps(data, default=lambda o: o.__getstate__())
        rehydrated_data = json.loads(serialized, object_hook=object_hook)

        rehydrated_scope_info = rehydrated_data["inside"][0]
        self.assertIsInstance(rehydrated_scope_info, ScopeInfo)
        self.assertEqual(scope_info.call_info, rehydrated_scope_info.call_info)
        self.assertEqual(scope_info.per_name, rehydrated_scope_info.per_name)
