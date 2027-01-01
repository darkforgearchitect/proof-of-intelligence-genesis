import unittest
from poi_node import dev

class TestDevTrial(unittest.TestCase):
    def test_module_exports(self):
        self.assertTrue(hasattr(dev, 'main'))

if __name__ == '__main__':
    unittest.main()
