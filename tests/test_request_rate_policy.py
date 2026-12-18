import unittest
from gateway.request_rate_policy import RequestRatePolicy

class RatePolicyTests(unittest.TestCase):
    def test_independent_burst_refill_and_bounded_owner_tracking(self):
        clock=[0.0]
        policy=RequestRatePolicy(global_rate=4,global_burst=4,owner_rate=1,
                                 owner_burst=2,max_owners=2,clock=lambda:clock[0])
        self.assertTrue(policy.allow("alpha"))
        self.assertTrue(policy.allow("alpha"))
        self.assertFalse(policy.allow("alpha"))
        self.assertTrue(policy.allow("beta"))
        self.assertFalse(policy.allow("gamma"))
        self.assertTrue(policy.allow("beta"))
        self.assertFalse(policy.allow())
        clock[0]=1
        self.assertTrue(policy.allow("alpha"))
        self.assertFalse(policy.allow("gamma"))
        clock[0]=3
        self.assertTrue(policy.allow("gamma"))
        self.assertLessEqual(len(policy._owners),2)

    def test_invalid_configuration(self):
        for kwargs in ({"global_rate":0},{"owner_rate":float("nan")},{"max_owners":True}):
            with self.assertRaises(ValueError):
                RequestRatePolicy(**kwargs)

    def test_nonfinite_initial_and_later_clock(self):
        with self.assertRaises(ValueError):
            RequestRatePolicy(clock=lambda:float("nan"))
        clock=[0.0]
        policy=RequestRatePolicy(clock=lambda:clock[0])
        clock[0]=float("inf")
        with self.assertRaises(ValueError):
            policy.allow("alpha")
        clock[0]=0.0
        self.assertTrue(policy.allow("alpha"))
