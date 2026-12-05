import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_checkpoint import create_checkpoint
from gateway.nbos_signed_checkpoint import generate_keys,sign_checkpoint,verify_signed_checkpoint
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sessions import SessionFault

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SignedBackupRestoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_restored_copy_retains_owner_state_and_signed_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ("source","backup","trust"):
                (root/name).mkdir(mode=0o700)
            src=str(root/"source"/"db")
            dst=str(root/"backup"/"db")
            cp,pub,key,sig=(str(root/"trust"/name) for name in ("cp","pub","key","sig"))
            store=SQLiteSessionStore(src)
            record=await store.create(owner="alpha")
            sid,token=record["session_id"],record["session_token"]
            await store.execute(sid,token,"/local.set --name=x --value=7",0,dict,owner="alpha")
            create_checkpoint(src,cp)
            with patch.dict(os.environ,{"LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE":"isolated-restore-test-only"}):
                generate_keys(key,pub)
                sign_checkpoint(src,cp,key,sig)
            backup(src,dst)
            self.assertTrue(verify_signed_checkpoint(dst,cp,pub,sig)["signature_verified"])
            restored=SQLiteSessionStore(dst)
            state=await restored.inspect(sid,token,owner="alpha")
            self.assertEqual((state["version"],state["registers"]),(1,{"x":7}))
            with self.assertRaises(SessionFault):
                await restored.inspect(sid,token,owner="beta")
            with self.assertRaises(SessionFault):
                await restored.inspect(sid, "invalid-token", owner="alpha")
