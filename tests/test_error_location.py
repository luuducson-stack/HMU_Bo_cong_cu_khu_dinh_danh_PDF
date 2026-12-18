"""A failure is reported at the project frame that raised it, found by path and not by a list of file names."""

import unittest

from hmu import system
from hmu.errors import extract_code_location


class ErrorLocationTests(unittest.TestCase):
    def test_frame_inside_hmu_package_is_reported_by_function_name(self):
        try:
            system.try_lock(None)
        except AttributeError as exc:
            location = extract_code_location(exc)
        self.assertEqual(location['file'], '__init__.py')
        self.assertEqual(location['function'], 'try_lock')


if __name__ == '__main__':
    unittest.main()
