import unittest
from gateway.nbos_reference import app
from gateway.service_identity import required_capability

class ReferenceRoutePolicyTests(unittest.TestCase):
    def test_every_declared_reference_operation_has_capability(self):
        sample="a"*24
        seen=set()
        for route in app.routes:
            path=getattr(route,"path","")
            if path in ("/","/openapi.json","/docs","/docs/oauth2-redirect","/redoc"):
                continue
            for method in getattr(route,"methods",set()) or set():
                if method=="HEAD":
                    continue
                concrete=path.replace("{session_id}",sample)
                self.assertIsNotNone(required_capability(method,concrete),(method,path))
                seen.add((method,path))
        self.assertIn(("POST","/sessions/{session_id}/execute"),seen)
        self.assertIn(("GET","/nbos/v1/capabilities"),seen)
        self.assertIsNone(required_capability("GET","/docs"))
