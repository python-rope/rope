import secrets
from unittest.mock import patch

from rope.base import versioning
from ropetest import testutils


class VersionHashTest(testutils.ProjectTestCase):
    def test_version_hash_is_constant(self):
        version_hash_1 = versioning.calculate_version_hash(self.project)
        version_hash_2 = versioning.calculate_version_hash(self.project)
        self.assertIsInstance(version_hash_1, str)
        self.assertEqual(version_hash_1, version_hash_2)

    def test_version_hash_varies_on_rope_version(self):
        actual_version_hash = versioning.calculate_version_hash(self.project)
        with patch("rope.VERSION", "1.0.0"):
            patched_version_hash = versioning.calculate_version_hash(self.project)
        self.assertNotEqual(actual_version_hash, patched_version_hash)

    def test_version_hash_varies_on_user_preferences(self):
        actual_version_hash = versioning.calculate_version_hash(self.project)
        self.assertIs(False, self.project.prefs.get("automatic_soa"))
        self.project.prefs.set("automatic_soa", True)
        patched_version_hash = versioning.calculate_version_hash(self.project)
        self.assertNotEqual(actual_version_hash, patched_version_hash)

    def test_version_hash_varies_on_get_file_content(self):
        actual_version_hash = versioning.calculate_version_hash(self.project)
        with patch("rope.base.versioning._get_file_content", return_value=secrets.token_hex()):
            patched_version_hash = versioning.calculate_version_hash(self.project)
        self.assertNotEqual(actual_version_hash, patched_version_hash)
