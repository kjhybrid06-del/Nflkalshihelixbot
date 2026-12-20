import unittest
from decision import gate
class GateTests(unittest.TestCase):
 def test_small_sample(self): self.assertIsNone(gate(10,10,30))
 def test_low_probability(self): self.assertIsNone(gate(85,100,30))
 def test_expensive(self): self.assertIsNone(gate(990,1000,90))
 def test_pass(self): self.assertGreater(gate(990,1000,50),.85)
