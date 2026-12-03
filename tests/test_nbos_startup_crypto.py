"""Real cryptographic startup-gate tests, independent of the HTTP runtime."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from gateway.nbos_sqlite_audit import append_audit, init_audit
from gateway.nbos_sqlite_checkpoint import create_checkpoint
from gateway.nbos_signed_checkpoint import generate_keys, sign_checkpoint
from gateway.nbos_startup_integrity import (
    CHECKPOINT, PUBLIC_KEY, REQUIRED, SIGNATURE, SQLITE_PATH,
    verify_startup_integrity,
)


@unittest.skipUnless(hasattr(os, 'getuid'), 'POSIX custody required')
class StartupCryptoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        state, trust = root / 'state', root / 'trust'
        state.mkdir(mode=0o700)
        trust.mkdir(mode=0o700)
        self.db, self.old = state / 'current.sqlite', state / 'old.sqlite'
        self.cp, self.sig = trust / 'checkpoint.json', trust / 'signature.json'
        self.pub = trust / 'public.pem'
        private = trust / 'private.pem'
        self.db.touch(mode=0o600)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE reference_sessions (session_id TEXT, version INTEGER)')
            db.commit()
            init_audit(db)
            append_audit(db, 'session-a', 'create', 0, 1000)
            db.commit()
            with closing(sqlite3.connect(self.old)) as old:
                db.backup(old)
            self.old.chmod(0o600)
            append_audit(db, 'session-b', 'create', 0, 2000)
            db.commit()
        create_checkpoint(str(self.db), str(self.cp))
        with patch.dict(os.environ, {'LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE': 'isolated-regression-test-only'}):
            generate_keys(str(private), str(self.pub))
            sign_checkpoint(str(self.db), str(self.cp), str(private), str(self.sig))
        self.env = {REQUIRED: '1', SQLITE_PATH: str(self.db), CHECKPOINT: str(self.cp),
                    PUBLIC_KEY: str(self.pub), SIGNATURE: str(self.sig)}

    def reject(self, **overrides):
        with self.assertRaisesRegex(RuntimeError, '^NBOS startup integrity verification failed$'):
            verify_startup_integrity({**self.env, **overrides})

    def test_valid_signature_and_prefix(self):
        self.assertTrue(verify_startup_integrity(self.env))

    def test_append_after_checkpoint(self):
        with closing(sqlite3.connect(self.db)) as db:
            append_audit(db, 'session-c', 'create', 0, 3000)
            db.commit()
        self.assertTrue(verify_startup_integrity(self.env))

    def test_older_backup_rejected(self):
        self.reject(**{SQLITE_PATH: str(self.old)})

    def test_checkpoint_tampering_rejected(self):
        record = json.loads(self.cp.read_text())
        record['created_unix_ms'] += 1
        self.cp.write_text(json.dumps(record))
        self.reject()

    def test_signature_tampering_rejected(self):
        record = json.loads(self.sig.read_text())
        record['signature'] = ('B' if record['signature'][0] == 'A' else 'A') + record['signature'][1:]
        self.sig.write_text(json.dumps(record))
        self.reject()

    def test_audit_tampering_rejected(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE reference_audit SET action='revoke' WHERE seq=1")
            db.commit()
        self.reject()

    def test_wrong_key_rejected(self):
        other = self.pub.with_name('other.pem')
        with patch.dict(os.environ, {'LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE': 'isolated-regression-test-only'}):
            generate_keys(str(other.with_name('other-private.pem')), str(other))
        self.reject(**{PUBLIC_KEY: str(other)})
