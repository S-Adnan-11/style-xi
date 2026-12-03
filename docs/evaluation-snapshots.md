# Frozen evaluation inputs

Capture an evaluation bundle outside every Git worktree:

```powershell
.\.venv\Scripts\python.exe -B scripts/evaluation_snapshot.py capture --campaign <campaign.json> --protocol <protocol.md> --match-holds <holds.json> --output <snapshot-directory>
```

Capture uses the collector's shared account run lock and campaign lock. It reads
the latest completed batch and checks the campaign, accepted replay, calendar,
holds and gate. Uncertain requests, failed requests, unreviewed validation failures
or a changed input prevent publication. No credential or provider request is needed.

For a campaign resumed with a [collection disposition](campaign.md#resume-past-one-quarantined-fixture),
pass `--collection-disposition <disposition.json>` to capture. The collector's exact
validator checks the campaign, fixture, response-body and failure bindings. Only
the retained checkpoint validation halt can be accepted, and only for that one
fixture with an active whole-match analytical hold. Account/ledger halts, other
invalid fixtures and a halted latest batch still prevent publication. Both general
analytical gates must remain closed.

The bundle contains `input-manifest.json`, exact `ledger.json`, `account.json` and
`checkpoint.json` bytes, plus the campaign, batch, protocol, holds, gate, source
responses, baseline evidence, history ledgers and supplied code files. Source files
have short local names; their original provenance strings remain in the manifest.
When supplied, the exact disposition bytes and its failure descriptor are included
as `collection-disposition.json` and `quarantine-failure.json`, with manifest pins.
Replay excludes the whole quarantined fixture, including valid-looking teammates,
before checking the accepted-import fingerprint. Its source evidence stays bundled.

Package Python files are included by default. Add private evaluation code with
repeatable `--implementation-file LABEL PATH` pairs. `--engine-file LABEL PATH`
pairs replace the default engine file set. `--code-revision` records an optional
revision label; file hashes identify the actual code. To preserve an existing
manifest, pass `--input-manifest` and the same code mappings and revision. Every
pin must match the locked inputs; a stale manifest is not silently updated.

Copied inputs are hashed and replayed in staging. Capture then reserves a new
destination, moves the files, verifies them again and publishes `READY.json` last
with an atomic file link. Existing destinations are never overwritten. Interrupted
captures can leave an incomplete destination or `.capture-*` directory; the verifier
rejects unpublished bundles. Inspect these privately and choose a new destination
rather than resuming or replacing partial files. `.capture-*` is reserved for staging.

Save the returned snapshot and input-manifest fingerprints separately. Verify a
published bundle using its snapshot fingerprint:

```powershell
.\.venv\Scripts\python.exe -B scripts/evaluation_snapshot.py verify <snapshot-directory> --expected-sha256 <capture-fingerprint>
```

Verification reads only snapshot-relative copies. It does not follow the original
manifest paths or inspect current acquisition state. Later collection, unavailable
live files and moving the complete bundle do not invalidate it. Missing or changed
files, invalid control anchors, unsafe paths and incomplete publication fail.
Retaining the capture fingerprint also detects replacement of the bundle's index.

For Python use, `capture_evaluation_snapshot()` accepts the optional
`collection_disposition` path and returns the fingerprints. A disposition explicitly
supplied to the `Campaign` is also used when no capture override is given.
`verify_evaluation_snapshot()` returns aggregate verification metadata.
`read_evaluation_snapshot()` returns the verified inputs in memory for an existing
evaluation workflow. Keep generated reports separate from the immutable bundle.
These functions do not fit profiles, score players or change analytical gates.
Verification resolves disposition and failure evidence from the bundle, just like
the other inputs. Older bundles without disposition artifacts remain supported.
