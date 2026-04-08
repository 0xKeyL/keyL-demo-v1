import unittest

from demo_target.buggy_math import divide


class DivideTests(unittest.TestCase):
    def test_divide_returns_quotient(self) -> None:
        self.assertEqual(divide(8, 2), 4)


if __name__ == "__main__":
    unittest.main()
