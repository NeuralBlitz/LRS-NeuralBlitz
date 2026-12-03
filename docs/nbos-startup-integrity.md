# NBOS signed-checkpoint startup integrity

Status: experimental, single-host, opt-in; isolated cryptographic regression passed, full runtime and CI validation pending.

The reference runtime can require an independently retained signed audit
checkpoint before initializing its SQLite session store. This is not
continuous attestation, enterprise identity, or a production deployment.

## Configuration

Install the normal pinned gateway dependencies and the optional
`gateway/requirements-checkpoint-signing.txt` dependencies. Provision an
existing owner-only SQLite database and independently retained checkpoint,
signature and trusted public key following [signed checkpoints](nbos-signed-checkpoints.md).

Set all four absolute paths in the service environment:

- `LRS_NBOS_REFERENCE_SQLITE_PATH`: existing 0600 SQLite database.
- `LRS_NBOS_STARTUP_CHECKPOINT`: trusted checkpoint JSON.
- `LRS_NBOS_STARTUP_PUBLIC_KEY`: independently trusted Ed25519 public key.
- `LRS_NBOS_STARTUP_SIGNATURE`: detached signature JSON.

Set `LRS_NBOS_STARTUP_INTEGRITY_REQUIRED=1` in managed deployments to
require verification even if all trust paths are accidentally omitted.
Only `0` and `1` are accepted flag values. Any presence of a startup trust
variable enables enforcement, even with the flag set to `0`; incomplete
or empty values fail startup. With the flag absent or `0` and no trust
variables set, the existing development behavior is unchanged. Protect
the service environment itself against unauthorized changes. Do not put private signing
keys or signing passphrases into the runtime environment.

Start the reference process using its existing loopback launch procedure.
A configured verification failure terminates module initialization with a
fixed error message; it does not create a replacement database or fall back
to memory. A valid journal extension beyond the trusted checkpoint is allowed.

## Recovery and trust boundaries

Keep the newest trusted checkpoint and public key under independent custody.
Stop all writers and quiesce administrative restore operations before changing
the database or trust inputs. Protect paths against replacement throughout
startup and operation. Restore a consistent SQLite backup, then launch with
the independently retained checkpoint; never select an older checkpoint
merely to make a rollback pass. Investigate a failed check before serving
requests.

The gate verifies the journal snapshot before store initialization. It does
not lock out a same-UID adversary between verification and initialization,
protect against subsequent database replacement, attest register contents,
or provide monotonic external checkpoint retention. It cannot detect
rollback of uncheckpointed events, or rollback of both the database and
the operator-supplied trust anchor. Signing and key rotation remain offline
operator responsibilities.

## Validation

```sh
python -m unittest discover -s tests -p 'test_nbos_startup_integrity.py' -v
```

Tests cover partial configuration, missing databases, custody, sanitized
errors, real Ed25519 verification, later appends and older-backup rejection
through actual reference-module subprocess imports. Test presence is not
evidence of a passing run.

The independent cryptographic regression `tests/test_nbos_startup_crypto.py`
was executed locally on Linux with Python 3.13.5, SQLite 3.46.1 and
cryptography 46.0.4: eight test methods passed in 2.292 seconds. Before
hardening, three FIFO trust-input subcases timed out at two seconds each;
nonblocking file opens followed by regular-file checks resolved these
observed failures. Tested source and regression Git blob hashes match
commit `94c3ddd34a33cf17d41bc5cff7527e1c45f3f312`. This isolated suite
uses a minimal SQLite fixture, not the full session-store or HTTP runtime.
The separately committed runtime integration test and complete CI suite
remain unverified.
