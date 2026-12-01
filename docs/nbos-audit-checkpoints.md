# NBOS SQLite mutation-audit checkpoints

**Pre-production, manual operator workflow.** This feature adds a small,
read-only SQLite journal snapshot and a separate JSON checkpoint handoff.
It applies **only** to the optional local SQLite-backed
[reference sessions](nbos-reference-sessions.md) and their
[transaction-bound mutation audit](nbos-sqlite-audit.md), not to the root
gateway or in-memory sessions.

A checkpoint fixes the exact SHA-256 journal head at a particular event
sequence. Verification first checks the **entire journal hash chain**, then
requires the retained checkpoint's head to occur at its exact sequence.
Legitimate newer events are allowed. A valid-looking local database that
has been restored to a **shorter prefix** or whose checkpointed history
has been **coherently rehashed** fails verification.

## Reproducible local commands

Keep the database and checkpoint in **different** directories. The checkpoint
directory must already exist, be owned by the current OS user, have no
group/other permission bits, and not contain symlinked path components. A
new checkpoint is created exactly once with permissions **0600**. Existing
checkpoint files are **never overwritten**.

~~~sh
umask 077
mkdir -p "$HOME/.local/share/neuralblitz/reference-private"
mkdir -p "$HOME/.local/share/neuralblitz/checkpoint-handoff"
chmod 700 "$HOME/.local/share/neuralblitz/reference-private" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff"

# Requires a previously initialized SQLite reference-session database
# with at least one committed journal event.
python -m gateway.nbos_sqlite_checkpoint create \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/nbos-head-001.json"

# After transferring this file into separately trusted custody, verify
# the current or restored SQLite database against the retained checkpoint.
python -m gateway.nbos_sqlite_checkpoint verify \
  "$HOME/.local/share/neuralblitz/reference-private/sessions.sqlite" \
  "$HOME/.local/share/neuralblitz/checkpoint-handoff/nbos-head-001.json"
~~~

The create command prints only `ok`, `events`, and `head_hash`.
The verify command prints `ok`, `checkpoint_events`,
`current_events`, and `current_head_hash`. A mismatch, malformed
checkpoint, insecure checkpoint file, missing data, truncated history or
broken journal causes a nonzero exit. A checkpoint file contains
`format`, `events`, `head_hash` and `created_unix_ms`, and
**never** contains credentials, session IDs, NBCL programs or register data.

The optional [Ed25519 signed-checkpoint tool](nbos-signed-checkpoints.md) can sign these unchanged checkpoint records with an encrypted offline private key and verify signatures against an independently distributed public key. Signing does not automatically publish, notarize or immutably retain the checkpoint.

**Important:** Creating a checkpoint in a second directory on the same
machine does **not** make it independently trustworthy. An operator must
transfer the generated file to a separate, access-controlled system (for
example, an immutable organizational artifact store or offline removable
media with appropriate custody). This repository does not automatically
upload, timestamp, notarize or protect that copy; optional offline signing requires a separate operator-controlled tool. Verification assumes
the operator has retrieved the **authentic, separately retained** file.

## Backup and restoration boundary

Use **SQLite's online backup API** or a verified consistent snapshot;
do not copy only the main SQLite database file while WAL writes are
active. A checkpoint is **not a database backup** and contains no
session contents. To test a candidate restore, verify its full journal
and exact retained checkpoint *before* accepting it for service.
A candidate restored to a point before a trusted checkpoint must be
rejected. The reference-service startup integrity check alone does not
know about off-host checkpoints.

The checkpoint CLI uses a read-only transaction for its journal snapshot,
so a live writer can append more records after that transaction without
invalidating the earlier checkpoint. Checkpoint creation fsyncs the file
and parent directory on supported POSIX filesystems, creates with
`O_EXCL | O_NOFOLLOW` and refuses empty journals. Verification requires
an owner-only regular checkpoint file and a private external directory.
The database file is read without modifying its journal.

## Security limits

- **No automatic enforcement on server startup.** The operator must run
  the checkpoint verifier explicitly during restore or release review.
- **No built-in immutable timestamp authority.** Unsigned checkpoints can be forged by anyone controlling both database and checkpoint. Optional Ed25519 signatures add authenticity relative to an independently trusted public key and protected signer but do not implement timestamping or immutable publication.
  A checkpoint stored alongside the database protects neither.
- **No coverage after the checkpointed prefix.** Malicious rewrites of
  later uncheckpointed tail events cannot be detected by an earlier anchor;
  keep taking and separately retaining fresh checkpoints.
- **No proof of register-value integrity or who acted.** The journal
  commits to metadata only; there is no complete request access log,
  per-user identity, arbitrary NBCL verification, distributed storage or
  production-grade attestation.

The regression suite checks owner-only exclusive file creation, rejection
of weakened directory/file permissions, malformed JSON, read-only CLI
execution, legitimate later appends, earlier consistent SQLite snapshots,
checkpointed tail truncation, and a *fully recomputed* malicious local
hash chain that the previous journal-only verifier would accept.
These are strictly bounded, reproducible integrity checks—not a
third-party security assessment.
