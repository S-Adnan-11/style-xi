# Local model bundles

The app reads derived player-periods and fixed numeric models. It does not import
raw provider caches, train models, accept user model uploads or fetch portraits.
The repository includes one pre-trained fictional bundle. Its digest is pinned
in `style_xi.demo`; it works without credentials or network access.

Operator commands are separate from the app:

```powershell
python -m style_xi.operator --help
python -m style_xi.operator build --help
python -m style_xi.operator verify --help
python -m style_xi.operator activate --help
python -m style_xi.operator rollback --help
python -m style_xi.operator restore --help
```

Keep actual source data, derived packs, portraits and approval records outside the
checkout. `build` accepts a JSON object containing `periods`, a numeric model and
cards. It writes a new destination, verifies the bytes and writes `READY.json`
last. It refuses to overwrite a version. `--assets` optionally copies reviewed
rasters before completion; missing or revoked images use the app's fallback.
An interrupted candidate is never an active version.

## Trust and capability scope

A bundle cannot approve itself. The operator separately reviews source identity,
holds, feature semantics, model evidence and intended use, then registers the
exact content, model and period digests in a trusted JSON file. Retain the SHA-256
of that file independently. The launch environment supplies
`STYLE_XI_TRUST_FILE` and `STYLE_XI_TRUST_SHA256`; neither is an app input.

The register has schema version 1, kind `style_xi_operator_trust`, a `held_matches`
array of provider/match identities and an `artifacts` object. Each artifact entry
has these fields:

| Field | Meaning |
| --- | --- |
| `directory` | Relative directory contained under the register's parent |
| `sha256` | Exact `bundle.json` byte digest |
| `model_sha256`, `periods_sha256` | Canonical component digests from the verified receipt |
| `capabilities` | Approved subset of `profiles`, `retrieval`, `clusters`, `historical`, `export` |
| `revoked` | Explicit boolean withdrawal |
| `decision` | `fictional` or bounded `private_statistical_style` |
| `evidence_sha256` | External review/evaluation receipt digest |
| `hold_watch` | Optional `{path, sha256}` for an external hold registry under the register's parent |
| `asset_watch` | Optional `{path, sha256}` for an external asset-rights/revocation manifest |

The verifier requires every training period in the catalog and reconciles the
training population digest. Held fixtures are checked across training and serving
rows. It rejects altered numeric state, unknown schemas, missing completion,
unsafe paths and symlink escape. Files are bounded before parsing. No pickle or
joblib objects are accepted.

`activate` verifies a registered candidate before atomically switching
`active.json`, preserving the previous version. `rollback` re-verifies that
previous version. Repeat `--artifact-id` to activate a set of model packs together;
rollback restores the previous set. The app offers only active, approved packs.
`restore` verifies an approved pack and recreates it at a fresh
destination, including available approved rasters; it does not overwrite or
approve the restored copy. Register its verified digests separately before use.

The app defaults to the fictional example. An operator-registered pack appears
as a separate dataset choice. It rechecks trust on each interaction; changed or
revoked trust invalidates a warm session. Read-only data caches are bounded and
keyed by trust and content identity. Notes remain session-specific.
An external hold watcher is checked before cached data is reused. Changed evidence
withdraws the affected pack until revalidation; unrelated packs remain available.

## Training example

```powershell
python examples/train_style_demo.py --destination outputs/trained-fictional-bundle
```

This trains sixty invented players across two explicit seasons. Only the earlier
season enters the fit. The result exercises training, grouping, reconstruction
and derived-bundle publication; it is not football evidence. The app uses the
checked-in pre-trained version and never refits on interaction.

For a simple distance example, suppose a fictional pair differs by two passes
per 90, that feature's training scale is two, and its family weight is one quarter.
Its squared contribution is `(2 / 2)² × 0.25 = 0.25`. If the other three features
match, distance is `sqrt(0.25) = 0.5`. Adding a candidate filter does not change it.
The app shows the raw differences, units, scales, weights and all contributions.
