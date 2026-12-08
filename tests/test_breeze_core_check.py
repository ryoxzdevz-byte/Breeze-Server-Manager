import unittest
from unittest import mock

from breeze import _breeze_core_check as check


class EnsureBreezeCoreTests(unittest.TestCase):
    def test_vendored_library_is_left_alone(self):
        with mock.patch.object(check, "VENDORED_CORE", True), \
                mock.patch.object(check, "breeze_core_available", return_value=False):
            check.ensure_breeze_core()

    def test_available_library_is_left_alone(self):
        with mock.patch.object(check, "VENDORED_CORE", False), \
                mock.patch.object(check, "breeze_core_available", return_value=True):
            check.ensure_breeze_core()

    def test_missing_library_explains_the_fix(self):
        with mock.patch.object(check, "VENDORED_CORE", False), \
                mock.patch.object(check, "breeze_core_available", return_value=False):
            with self.assertRaises(RuntimeError) as ctx:
                check.ensure_breeze_core()
        self.assertIn(check.REPAIR_HINT, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
