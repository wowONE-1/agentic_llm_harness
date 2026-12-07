import unittest
from export import export


class ExportTest(unittest.TestCase):
    def test_existing(self):
        self.assertEqual(export([('Ann', 34)]), 'name,age\nAnn,34\n')
