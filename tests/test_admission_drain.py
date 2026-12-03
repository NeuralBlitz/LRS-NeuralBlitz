import unittest
from gateway.request_admission import RequestAdmission

class AdmissionDrainTests(unittest.TestCase):
    def test_drain_refuses_new_work_but_releases_existing_lease(self):
        admission = RequestAdmission(total=2, per_service=1)
        with admission.admit("alpha") as accepted:
            self.assertTrue(accepted)
            admission.begin_drain()
            with admission.admit("beta") as rejected:
                self.assertFalse(rejected)
            self.assertEqual(admission.snapshot(), {"active": 1, "capacity": 2, "draining": True})
        self.assertEqual(admission.snapshot()["active"], 0)
        with admission.admit(None) as rejected:
            self.assertFalse(rejected)
