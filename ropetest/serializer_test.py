import json
import unittest

from rope.base.serializer import _js2py, json_to_python, python_to_json


def expected_encoded_simple_data(version):
    data = [
        (None, None),
        (4, 4),
        ("3", "3"),
        ({"hello": "world"}, {"hello": "world"}),
    ]
    return [[*d, version] for d in data]


class SerializerTest(unittest.TestCase):
    # (original_data, expected_encoded, version)
    EXPECTED_ENCODED_SIMPLE = [
        *expected_encoded_simple_data(version=1),
        *expected_encoded_simple_data(version=2),

        ((), {"$": "t", "items": []}, 1),
        ([], [], 1),
        (("hello",), {"$": "t", "items": ["hello"]}, 1),
        ((1, [2], "hello"), {"$": "t", "items": [1, [2], "hello"]}, 1),
        ([1, (2,), "hello"], [1, {"$": "t", "items": [2]}, "hello"], 1),
        ({"hello": ("hello", 1)}, {"hello": {"$": "t", "items": ["hello", 1]}}, 1),

        ((), [], 2),
        ([], {"$": "l", "items": []}, 2),
        (("hello",), ["hello"], 2),
        ((1, [2], "hello"), [1, {"$": "l", "items": [2]}, "hello"], 2),
        ([1, (2,), "hello"], {"$": "l", "items": [1, [2], "hello"]}, 2),
        ({"hello": ("hello", 1)}, {"hello": ["hello", 1]}, 2),
    ]

    # (original_data, expected_encoded, expected_references, version)
    EXPECTED_ENCODED_WITH_REFERENCES = [
        (
            {("hello", 1): "world"},
            {"0": "world"},
            [{"$": "t", "items": ["hello", 1]}],
            1,
        ),
        (
            {"4": "hello"},
            {"0": "hello"},
            ["4"],
            1,
        ),
        (
            {4: "hello"},
            {"0": "hello"},
            [4],
            1,
        ),
        (
            {None: "hello"},
            {"0": "hello"},
            [None],
            1,
        ),
        (
            {("hello", 1): "world"},
            {"0": "world"},
            [["hello", 1]],
            2,
        ),
        (
            {"4": "hello"},
            {"0": "hello"},
            ["4"],
            2,
        ),
        (
            {4: "hello"},
            {"0": "hello"},
            [4],
            2,
        ),
        (
            {None: "hello"},
            {"0": "hello"},
            [None],
            2,
        ),
    ]

    def _roundtrip(self, original_data, version):
        encoded = python_to_json(original_data, version)
        serialized = json.dumps(encoded)
        decoded = json.loads(serialized)
        rehydrated_data = json_to_python(decoded)

        self.assertEqual(encoded, decoded)
        self.assertEqual(original_data, rehydrated_data)
        return encoded

    def test_expected_encoded_simple(self):
        for original_data, expected_encoded, version in self.EXPECTED_ENCODED_SIMPLE:
            with self.subTest(original_data=original_data, version=version):
                encoded = self._roundtrip(original_data, version)
                self.assertEqual(version, encoded["v"])
                self.assertEqual(expected_encoded, encoded["data"])
                self.assertNotIn("references", encoded)

    def test_expected_encoded_with_references(self):
        for (
            original_data,
            expected_encoded,
            expected_references,
            version,
        ) in self.EXPECTED_ENCODED_WITH_REFERENCES:
            with self.subTest(original_data=original_data, version=version):
                encoded = self._roundtrip(original_data, version)
                self.assertEqual(version, encoded["v"])
                self.assertEqual(expected_encoded, encoded["data"])
                self.assertEqual(expected_references, encoded["references"])

    def test_rejects_unrecognized_object(self):
        cases = [
            (object(), TypeError),
            (4.8, TypeError),
            ({"$": "hello"}, ValueError),
        ]
        for version in [1, 2]:
            for original_data, exctype in cases:
                with self.subTest(original_data=original_data, version=version):
                    with self.assertRaises(exctype):
                        python_to_json(original_data, version)

    def test_unexpected_version_python_to_json(self):
        with self.assertRaisesRegex(ValueError, "Unexpected version"):
            python_to_json({"hello": ["world"]}, version=-123456)

    def test_unexpected_version_json_to_python(self):
        modified = python_to_json({"hello": ["world"]})
        modified["v"] = -123456
        self.assertIsInstance(modified["data"]["hello"], list)

        with self.assertRaisesRegex(ValueError, "Unexpected version"):
            json_to_python(modified)

        with self.assertRaisesRegex(ValueError, "Unexpected version"):
            _js2py(modified["data"], {}, modified["v"])

    def test_unexpected_dollar_object_type(self):
        modified = python_to_json({"hello": ["world"]})
        modified["data"]["$"] = "unexpected"

        with self.assertRaisesRegex(TypeError, "Unrecognized object of type"):
            json_to_python(modified)

    def test_unexpected_object_type(self):
        modified = python_to_json({"hello": ["world"]})
        modified["data"]["hello"] = ()

        with self.assertRaisesRegex(TypeError, 'Object of type "tuple" is not allowed'):
            json_to_python(modified)
