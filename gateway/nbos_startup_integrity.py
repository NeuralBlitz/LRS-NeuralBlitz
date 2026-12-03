"""Opt-in signed checkpoint verification before local reference startup.

This verifies a snapshot, not continuous attestation. The operator must retain
and supply the latest trusted checkpoint and protect all paths from replacement.
"""
import os
from pathlib import Path
import stat
from typing import Mapping

SQLITE_PATH = "LRS_NBOS_REFERENCE_SQLITE_PATH"
CHECKPOINT = "LRS_NBOS_STARTUP_CHECKPOINT"
PUBLIC_KEY = "LRS_NBOS_STARTUP_PUBLIC_KEY"
SIGNATURE = "LRS_NBOS_STARTUP_SIGNATURE"
REQUIRED = "LRS_NBOS_STARTUP_INTEGRITY_REQUIRED"
TRUST_INPUTS = (CHECKPOINT, PUBLIC_KEY, SIGNATURE)


def verify_startup_integrity(env: Mapping[str, str]) -> bool:
    """Fail closed on any partial or invalid protected-mode configuration."""
    try:
        required = env.get(REQUIRED, "0")
        if required not in ("0", "1"):
            raise ValueError("Invalid integrity enforcement flag")
        if required == "0" and not any(name in env for name in TRUST_INPUTS):
            return False
        names = (SQLITE_PATH, *TRUST_INPUTS)
        if not all(env.get(name) and os.path.isabs(env[name]) for name in names):
            raise ValueError("Incomplete trust configuration")
        db = Path(env[SQLITE_PATH])
        if db.resolve(strict=True) != db:
            raise ValueError("Database path must not traverse symlinks")
        parent = db.parent.stat(follow_symlinks=False)
        metadata = db.stat(follow_symlinks=False)
        if (not stat.S_ISDIR(parent.st_mode)
                or parent.st_uid != os.getuid()
                or stat.S_IMODE(parent.st_mode) & 0o077
                or not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.getuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600
                or metadata.st_nlink != 1):
            raise ValueError("Invalid database custody")
        # Optional dependency, deliberately imported only in protected mode.
        from gateway.nbos_signed_checkpoint import verify_signed_checkpoint
        result = verify_signed_checkpoint(
            env[SQLITE_PATH], env[CHECKPOINT], env[PUBLIC_KEY], env[SIGNATURE]
        )
        if result.get("ok") is not True or result.get("signature_verified") is not True:
            raise ValueError("Unverified startup checkpoint")
        return True
    except Exception:
        # Do not expose paths, checkpoint content or underlying exception data.
        raise RuntimeError("NBOS startup integrity verification failed") from None
