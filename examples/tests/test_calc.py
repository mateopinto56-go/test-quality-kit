import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from calc import add, is_adult  # noqa: E402


class CalcTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)

    def test_adult(self):
        # On purpose, age 18 is not tested: the "adult-boundary" mutant survives.
        self.assertTrue(is_adult(30))
        self.assertFalse(is_adult(5))
