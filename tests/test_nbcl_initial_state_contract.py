import unittest
from gateway.nbcl_subset import parse_program,run_program,SubsetSyntaxError

class InitialStateContractTests(unittest.TestCase):
    def test_invalid_state_not_coerced(self):
        for value in ([],False,0,"",[("x",1)],{"x":True},{"X":1}):
            with self.subTest(value=value):
                with self.assertRaises(SubsetSyntaxError):
                    parse_program("/status",initial_locals=value)
                with self.assertRaises(SubsetSyntaxError):
                    run_program("/status",lambda:self.fail("provider called"),initial_locals=value)
    def test_seed_snapshot_is_detached(self):
        initial={"x":1}
        def provider():
            initial["x"]=999
            return {}
        result=run_program("/status\n/local.add --name=x --value=1",provider,initial_locals=initial)
        self.assertEqual(result["final_locals"],{"x":2})
