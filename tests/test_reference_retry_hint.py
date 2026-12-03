import unittest
from gateway.nbos_reference import _session_failure
from gateway.nbos_sessions import SessionFault

class ReferenceRetryHintTests(unittest.TestCase):
    def test_transient_storage_error_only(self):
        for status,code in ((503,"reference_storage_busy"),(409,"session_version_conflict"),
                            (507,"reference_audit_full"),(404,"session_unavailable")):
            response=_session_failure(SessionFault(status,code))
            self.assertEqual(response.headers.get("retry-after"),"1" if status==503 else None)
            self.assertEqual(response.headers["cache-control"],"no-store")
