"""Optional Ed25519 signed checkpoints for local NBOS reference audit journals.

No private-key material is accepted over HTTP or written into the session DB.
Signer credentials must be kept separately from the DB and the checkpoint;
public keys are trusted only through explicit independent distribution.
"""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)

from gateway.nbos_sqlite_checkpoint import (
    CheckpointError, _absolute_path, _read_checkpoint, _unique_keys,
    verify_checkpoint_record,
)

from gateway.nbos_sqlite_audit import AuditIntegrityError

SIGNATURE_FORMAT = "nbos-reference-audit-signature/ed25519-v1"
_DOMAIN = b"NBOS_REFERENCE_AUDIT_CHECKPOINT_ED25519_V1\x00"
_MAX_BYTES = 4096


class SignatureError(ValueError):
    """Invalid signer custody, checkpoint signature or trusted verification key."""


def _private_parent(path: Path) -> None:
    parent = path.parent
    if parent.resolve(strict=True) != parent:
        raise SignatureError("Key or signature parent must not contain symlinks")
    mode = parent.stat(follow_symlinks=False)
    if (
        not hasattr(os, "getuid")
        or not stat.S_ISDIR(mode.st_mode)
        or mode.st_uid != os.getuid()
        or stat.S_IMODE(mode.st_mode) & 0o077
    ):
        raise SignatureError("Signer custody parent must be owner-only")
    if not hasattr(os, "O_NOFOLLOW"):
        raise SignatureError("O_NOFOLLOW support required")


def _read_file(path: Path, *, private: bool) -> bytes:
    if private:
        _private_parent(path)
    if not hasattr(os, "O_NOFOLLOW"):
        raise SignatureError("O_NOFOLLOW support required")
    # Do not block opening a FIFO before the regular-file check.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or metadata.st_size > _MAX_BYTES
        ):
            raise SignatureError("Signer input must be a bounded regular file")
        if private and (
            metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
        ):
            raise SignatureError("Private key or signature must be owner-only")
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise SignatureError("Signer input exceeds size limit")
    return raw


def _write_once(path: Path, data: bytes) -> None:
    _private_parent(path)
    if len(data) > _MAX_BYTES:
        raise SignatureError("Signer output exceeds size limit")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        dir_flags = os.O_RDONLY | os.O_NOFOLLOW
        if hasattr(os, "O_DIRECTORY"):
            dir_flags |= os.O_DIRECTORY
        directory = os.open(path.parent, dir_flags)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        if fd >= 0:
            os.close(fd)
            fd = -1
        os.unlink(path)
        raise


def _passphrase() -> bytes:
    value = os.environ.get("LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE", "")
    if not isinstance(value, str) or len(value) < 16 or len(value) > 1024:
        raise SignatureError("Encrypted signing key requires a passphrase of 16-1024 characters")
    return value.encode("utf-8")


def _public_der(public: Ed25519PublicKey) -> bytes:
    return public.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _fingerprint(public: Ed25519PublicKey) -> str:
    return hashlib.sha256(_public_der(public)).hexdigest()


def _canonical_checkpoint(record: dict) -> bytes:
    return json.dumps(
        record, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")


def generate_keys(private_path: str, public_path: str) -> dict:
    """Generate an encrypted, single-use-file PKCS8 key and trusted public PEM."""
    private_file = _absolute_path(private_path)
    public_file = _absolute_path(public_path)
    if private_file == public_file:
        raise SignatureError("Private and public key paths must differ")
    password = _passphrase()
    _private_parent(private_file)
    _private_parent(public_file)
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password),
    )
    public = private_key.public_key()
    public_pem = public.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    # Never replace an existing key file. Remove the newly created private
    # file if publishing the matching public file fails.
    _write_once(private_file, private_pem)
    try:
        _write_once(public_file, public_pem)
    except BaseException:
        private_file.unlink()
        raise
    return {"ok": True, "public_key_sha256": _fingerprint(public)}


def _load_private(private_path: str, db_path: Path) -> Ed25519PrivateKey:
    path = _absolute_path(private_path)
    if path.parent == db_path.parent:
        raise SignatureError("Signing key cannot reside beside session database")
    private_pem = _read_file(path, private=True)
    loaded = serialization.load_pem_private_key(
        private_pem, password=_passphrase(),
    )
    if not isinstance(loaded, Ed25519PrivateKey):
        raise SignatureError("Signer requires an Ed25519 private key")
    return loaded


def _load_public(public_path: str) -> Ed25519PublicKey:
    # Public verification material is supplied explicitly by the verifier.
    # It is NOT copied out of the untrusted signature envelope.
    pem = _read_file(_absolute_path(public_path), private=False)
    loaded = serialization.load_pem_public_key(pem)
    if not isinstance(loaded, Ed25519PublicKey):
        raise SignatureError("Verifier requires an Ed25519 public key")
    return loaded


def sign_checkpoint(
    database: str, checkpoint: str, private_key: str, output: str
) -> dict:
    db = _absolute_path(database)
    signed_path = _absolute_path(output)
    if signed_path.parent == db.parent:
        raise SignatureError("Signature must be outside database directory")
    _private_parent(signed_path)
    # The checkpoint is already verified against the full existing journal.
    record = _read_checkpoint(checkpoint, db)
    verify_checkpoint_record(db, record)
    key = _load_private(private_key, db)
    message = _DOMAIN + _canonical_checkpoint(record)
    signature = key.sign(message)
    envelope = {
        "format": SIGNATURE_FORMAT,
        "public_key_sha256": _fingerprint(key.public_key()),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    raw = (json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ) + "\n").encode("ascii")
    _write_once(signed_path, raw)
    return {"ok": True, "public_key_sha256": envelope["public_key_sha256"]}


def verify_signed_checkpoint(
    database: str, checkpoint: str, public_key: str, signature_file: str
) -> dict:
    db = _absolute_path(database)
    signature_path = _absolute_path(signature_file)
    if signature_path.parent == db.parent:
        raise SignatureError("Signature must be outside database directory")
    raw = _read_file(signature_path, private=True)
    envelope = json.loads(raw.decode("ascii"), object_pairs_hook=_unique_keys)
    if (
        not isinstance(envelope, dict)
        or set(envelope) != {"format", "public_key_sha256", "signature"}
        or envelope["format"] != SIGNATURE_FORMAT
        or not isinstance(envelope["public_key_sha256"], str)
        or len(envelope["public_key_sha256"]) != 64
        or not isinstance(envelope["signature"], str)
        or len(envelope["signature"]) != 88
    ):
        raise SignatureError("Invalid signed-checkpoint envelope")
    public = _load_public(public_key)
    if envelope["public_key_sha256"] != _fingerprint(public):
        raise SignatureError("Untrusted checkpoint signer public key")
    try:
        signature = base64.b64decode(
            envelope["signature"], validate=True,
        )
        if len(signature) != 64:
            raise SignatureError("Invalid Ed25519 signature length")
        record = _read_checkpoint(checkpoint, db)
        public.verify(signature, _DOMAIN + _canonical_checkpoint(record))
    except (InvalidSignature, ValueError) as exc:
        raise SignatureError("Checkpoint signature invalid") from exc
    verified = verify_checkpoint_record(db, record)
    return {**verified, "signature_verified": True,
            "public_key_sha256": _fingerprint(public)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline Ed25519 signing of NBOS SQLite audit checkpoints"
    )
    sub = parser.add_subparsers(dest="operation", required=True)
    generate = sub.add_parser("keygen")
    generate.add_argument("encrypted_private_key")
    generate.add_argument("public_key")
    signer = sub.add_parser("sign")
    signer.add_argument("database")
    signer.add_argument("checkpoint")
    signer.add_argument("encrypted_private_key")
    signer.add_argument("signature_file")
    verify = sub.add_parser("verify")
    verify.add_argument("database")
    verify.add_argument("checkpoint")
    verify.add_argument("trusted_public_key")
    verify.add_argument("signature_file")
    args = parser.parse_args(argv)
    try:
        if args.operation == "keygen":
            result = generate_keys(
                args.encrypted_private_key, args.public_key,
            )
        elif args.operation == "sign":
            result = sign_checkpoint(
                args.database, args.checkpoint,
                args.encrypted_private_key, args.signature_file,
            )
        else:
            result = verify_signed_checkpoint(
                args.database, args.checkpoint,
                args.trusted_public_key, args.signature_file,
            )
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError,
            sqlite3.Error, AuditIntegrityError) as exc:
        # Never echo paths, sensitive key material, checkpoints or programs.
        print("Signed checkpoint operation rejected: " +
              type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
