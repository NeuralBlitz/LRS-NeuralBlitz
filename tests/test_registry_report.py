import json
import unittest
from gateway.registry_report import report
from gateway.service_identity import CAPABILITIES

class RegistryReportTests(unittest.TestCase):
    def test_aggregate_only_no_identities_or_digests(self):
        raw=json.dumps({"private-alpha":{"token_sha256":"a"*64,"capabilities":["status"]},
                        "private-beta":{"token_sha256":"b"*64,"capabilities":[]},
                        "private-gamma":{"token_sha256":"c"*64,"capabilities":sorted(CAPABILITIES)}})
        result=report(raw)
        self.assertEqual(result["services"],3)
        self.assertEqual(result["empty_grants"],1)
        self.assertEqual(result["all_capability_grants"],1)
        self.assertEqual(result["capability_counts"]["status"],2)
        self.assertNotIn("private-",json.dumps(result))
        self.assertNotIn("a"*64,json.dumps(result))
