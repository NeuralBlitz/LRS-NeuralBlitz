# Signed NBOS reference audit checkpoints — offline Ed25519

**Status: pre-production, manual, opt-in and single-host.** This feature
signs the already [retained NBOS SQLite audit checkpoint](nbos-audit-checkpoints.md)
using an **Ed25519** private key whose PKCS8 PEM file is encrypted at rest.
The verifier requires a **separately supplied trusted Ed25519 public key**,
not a key chosen by the signed payload. It checks both the signature and
the original journal's exact checkpointed prefix. No signing keys, passphrases,
signature files or checkpoints are sent to any NBOS HTTP endpoint.

## Dependency boundary

The core gateway intentionally does **not** install the cryptographic library.
On a trusted offline signing/verification workstation, install the isolated,
version-pinned Python 3.11 requirements:

~~~sh
python -m pip install -r gateway/requirements-checkpoint-signing.txt
~~~

This uses the `cryptography` Ed25519 implementation with version-pinned,
binary-only optional packages. These requirements are **not a
hash-verified supply-chain lock**, and a pinned version does not constitute a
cryptographic audit. The normal ASGI gateway and in-memory reference modes
remain unchanged.

## Reproducible manual workflow

Run from the repository root. Directories containing private keys, signatures
and checkpoints must be pre-created, owned by the OS user, and restricted to
mode **0700**. Signing keys and signatures are written with **0600**, use
exclusive/no-follow creates, and never overwrite pre-existing files. Do not
place any of these files in the Git checkout, the SQLite data directory,
a world-readable location, an HTTP server, or a shared volume.

~~~sh
umask 077
mkdir -p "$HOME/.local/share/neuralblitz/checkpoint-keys" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff"
chmod 700 "$HOME/.local/share/neuralblitz/checkpoint-keys" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff"

# Supply a sufficiently long signing-key passphrase without putting it on
# the command line or in shell history. Do not log this environment value.
read -rs -p "Offline checkpoint signing passphrase: " LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE
echo
export LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE

# One-time generation. Existing key paths are NEVER replaced.
python -m gateway.nbos_signed_checkpoint keygen \
  "$HOME/.local/share/neuralblitz/checkpoint-keys/private-encrypted.pem" \
  "$HOME/.local/share/neuralblitz/checkpoint-keys/public.pem"

# First create a checkpoint from an already initialized SQLite DB with
# at least one committed audit mutation. Give each checkpoint a unique name.
python -m gateway.nbos_sqlite_checkpoint create \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/head-001.json"

python -m gateway.nbos_signed_checkpoint sign \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/head-001.json" \
  "$HOME/.local/share/neuralblitz/checkpoint-keys/private-encrypted.pem" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/head-001.signature.json"

unset LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE

# Verification requires only the trusted public key, the retained checkpoint
# and its detached signature; the private key/passphrase are not needed.
python -m gateway.nbos_signed_checkpoint verify \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/head-001.json" \
  "$HOME/.local/share/neuralblitz/checkpoint-keys/public.pem" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/head-001.signature.json"
~~~

The CLI reports only fixed status fields, the public-key SHA-256 fingerprint
of the DER SubjectPublicKeyInfo, and (for verification) journal sequence
and head hashes. The signature is detached and encoded in a versioned JSON
envelope. The Ed25519 message is a domain-separated, canonical JSON encoding
of the **entire validated checkpoint record**. The signature envelope
contains a key fingerprint and Base64 signature, **not** a public key or
private material.

The verifier checks that the explicitly trusted public key matches the
signature's fingerprint, verifies Ed25519 against the checkpoint, and
only then verifies the complete SQLite journal and its anchored prefix.
Changing the checkpoint, envelope signature, verifying key, or checkpointed
journal history produces a nonzero exit. A *legitimate* later journal append
is allowed; a signed checkpoint does not require the journal head to stay
frozen forever.

## Key trust and custody are essential

Transfer the **public key** and its fingerprint using an independently
authenticated channel. A public key taken from the same untrusted source as
a forged signature offers no independent trust. Preserve the encrypted
private key and passphrase separately under operator control; compromise of
both would permit forged signatures. If the key is compromised, **do not**
interpret previously or subsequently signed checkpoints as independently
authentic without an established key-rotation and trusted-timestamp policy.

Separately retain the checkpoint plus detached signature (preferably under
immutable organizational custody), and an authenticated copy of the trusted
public key/fingerprint. A directory alongside the database is **not** an
independent archive. This implementation deliberately performs no automatic
upload, immutable publication, external timestamping, certificate validation,
key rotation, revocation, multi-signature quorum or production key management.

An Ed25519 signature authenticates a record *relative to the possession of
the private key*. It does not prove which human signed it, when the record
was generated, that a session was legitimately authorized, or that register
values match historical reality. The audit chain covers mutation metadata
only. Manual verification must occur **before** accepting restored data.
Normal NBOS server startup does not automatically reject a DB rolled back
to an earlier but internally consistent (and locally unsigned) journal.

## What CI actually verifies

The dedicated `tests/test_nbos_signed_checkpoint.py` suite runs on
Linux/Python 3.11 with pinned optional crypto dependencies. It exercises
real key generation, password-encrypted PEM serialization, private file
permissions, signature verification using an independently supplied public
key, wrong-key rejection, changed checkpoint rejection, wrong-passphrase
rejection, malformed signature files, symlink and overwrite protection,
older SQLite online-backup rejection, append-only journal extension and
real CLI subprocess invocations. Passing these tests does **not**
constitute external cryptographic certification or real-world key-custody
validation.
