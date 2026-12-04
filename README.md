# Style-XⅠ

Explainable football statistical-style scouting. Choose a player at a particular
club and period, find the closest measured activity patterns, explore learned
K-Means groups, compare candidates and keep portable scouting notes. Lower distance
means closer measured activity; it does not measure ability or recruitment success.

The local app starts with pre-trained fictional data. Operator-registered derived
model packs use a separate digest and capability boundary. No real source data,
models, portraits or credentials are distributed in this repository. The original
v1/v2 comparison methods and data-preparation CLI remain available.

## Setup

Use standard CPython 3.15.1 x64 and Git. Clone the repository, then run commands
from its root. In Windows PowerShell:

```powershell
git clone https://github.com/S-Adnan-11/style-xi.git
cd style-xi
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

On Linux x86_64 with Python 3.15.1 installed:

```sh
git clone https://github.com/S-Adnan-11/style-xi.git
cd style-xi
python3.15 -m venv .venv
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements.txt
.venv/bin/python -m pip check
```

Use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe` in the commands
below on Linux. No environment activation or package installation of this source
tree is needed. Dependencies download from PyPI during setup; the fictional app
and examples then run offline.

`requirements.txt` is the shared lock for all runtime dependencies, including the
numerical and UI libraries. Versions stay the same on both platforms; hashes
identify the Windows and Linux wheels. The Linux wheels require glibc 2.28 or
newer. CI checks Windows Server 2025 and Ubuntu 24.04 with standard CPython 3.15.1
x64. Other Python versions, operating systems and architectures are untested.

## Local scouting app

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
```

Open <http://127.0.0.1:8501>. Stop with **Ctrl+C**. Loopback binding, XSRF
protection and disabled usage telemetry are the default local configuration.

**Find a match** starts with a player, club and reference season. Choose candidate
seasons independently, then narrow the target pool by competition, observed
position, exposure or verified age. Name and club search handle accents. Missing
metadata stays unavailable. Filters narrow candidates without refitting the model;
exact ties share a rank, and the same person is excluded across spells and seasons.

Result rows show the club, period and exposure. Open a match detail for raw rates,
units, differences, scales, weights and contributions. **Style groups** explains
measured centroid tendencies and lists members and representatives. The optional
style map is a labelled PCA projection; ranks still use the full feature space.
Groups are unavailable when separation, size or stability checks fail.

**Compare** accepts two to four compatible player-periods. Charts have table
alternatives and narrow-screen layouts. Counts, efficiency, exposure and source
coverage remain separate from activity distance. Same-person periods may be viewed
descriptively without emitting a replacement distance.

Save candidates to named **Shortlists**, add plain-text observations and undo a
removal or clear. **Prepare downloads** captures the saved workspace after editing;
download portable JSON or a Markdown report with current model evidence and source
limits. Import previews validate before replacing the session's lists. Stale periods
keep their original identity and notes. Notes stay local to the current session;
download a workspace to retain them between sessions.

The fictional example contains sixty invented people across two seasons. Its fixed
model was trained on the earlier season; the app never trains on page interaction.
**Model & data** explains definitions, available periods, training and limitations.
Approved local portraits work offline and carry credits; unavailable images use
initials. Local light/dark appearance is available in the header.

See [model training](docs/model.md), [portable workspaces](docs/workspace.md),
[historical adapters](docs/historical.md), [portrait assets](docs/assets.md) and
[operator build/verify/activate/rollback/restore](docs/operator.md).

The original Lantern/Harbour comparison interface remains reproducible:

```powershell
.\.venv\Scripts\python.exe -m streamlit run examples/baseline_app.py
```

Its [walkthrough](docs/scouting-workflow.md) describes that baseline interface.

## Offline example

```powershell
.\.venv\Scripts\python.exe examples/synthetic_demo.py
.\.venv\Scripts\python.exe -m style_xi import-cache --input data/synthetic --output outputs/sample.json
.\.venv\Scripts\python.exe -m style_xi profiles --input outputs/sample.json --output outputs/profiles.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The example generates fictional IDs and statistics locally. No provider dataset,
credential or downloaded response is bundled. Keep runtime inputs under `data/`
and generated outputs under `outputs/`; both are ignored by Git.

The CLI prints a readable summary and writes structured profiles. All names, clubs,
competitions, IDs and statistics in the example are fictional. Aster Vale records
100 passes over 120 accepted minutes: 75 passes per 90, with 82 successful out of
100 for 82% success. Bram Quill records 20 dribbles over 120 minutes, with 50%
success. Cora Flint has a collected row with a missing interception count, so that
entire row is quarantined and her profile shows only one of two collected player
matches accepted. Aster's other club and playoff sample stay separate.

Use `build_profiles(import_result)` from `style_xi.profiles` for the reusable API.
It consumes the existing import result, retaining player, club, competition,
season and stage IDs. Names are display labels only. Each metric reports valid-input
rows against eligible accepted rows; each profile also reports attributable
exclusions and provider-manifest coverage. A zero-attempt ratio is unavailable,
with a reason. Missing metric inputs never become zero or partial full-scope totals.
See the [metric contract and profile schema](docs/profiles.md) for formulas,
required fields, definitions and limitations.

For the complete CI check, use a fresh checkout with no `data/` or `outputs/`:

```powershell
.\.venv\Scripts\python.exe scripts/check_offline.py
```

This checks dependencies, imports, the full offline test suite, the documented
fictional CLI sequence, Streamlit AppTest and a temporary loopback server. It
removes provider credentials from child environments and detects non-loopback
Python socket attempts, including DNS lookups. The server is stopped afterward.
The health check verifies startup; it does not verify browser appearance.
Generated fictional files remain ignored. The check runs on main-branch pushes
and pull requests through [Offline checks](https://github.com/S-Adnan-11/style-xi/actions/workflows/offline.yml).

## Fictional activity comparison

```powershell
.\.venv\Scripts\python.exe examples/similarity_demo.py
.\.venv\Scripts\python.exe -m style_xi compare --input outputs/fictional-profiles.json --cohort data/similarity/cohort.json --query highlightly/900301/2025/regular/900101/901201 --min-minutes 90 --min-appearances 2 --limit 5 --output outputs/neighbours.json
```

This example uses the existing importer and profile functions with fictional match
counts. Its declared reference has five fictional midfield examples in one competition,
season and regular-season stage. Version 2 uses passes, dribbles, provider-recorded duels
and shots excluding blocks per 90, with equal family weights. Version 1 preserves the
original tackle feature and fictional source inputs; [reproduction commands](docs/similarity.md#revision-and-original-method-reproduction)
keep its output reproducible. The result includes reference means/scales,
eligibility decisions, raw and standardized deltas and each squared-distance contribution.
**Lower distance means closer recorded activity patterns**, not greater player ability.

Mira and Neri tie as close patterns; a genuine zero-activity profile remains eligible.
Missing-input and short samples are excluded, as are the query player's other club
and playoff. The missing-input fixture is explicitly labelled: one count is removed
after raw validation to exercise the existing profile missingness boundary. Raw-record
acceptance rules remain unchanged. All generated files are ignored and require no
credentials, private files or network. See [the comparison contract](docs/similarity.md)
for the numerical method, cohort format, limitations and reusable API.

## Offline fictional stability check

```powershell
.\.venv\Scripts\python.exe examples/stability_demo.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_stability.py -v
```

This reuses the importer and profile aggregation with six invented matches and an
explicit `2025-07-01` date cutoff. Each player-team sample stays in its provider,
league, season and stage. Earlier and later windows must independently meet the
candidate screen of **180 recorded minutes and three appearances**, with complete
v2 inputs. Match holds apply before splitting and aggregation.

The fictional player records 90 passes in 180 earlier minutes and 108 in 180 later
minutes: **45 and 54 per 90, an absolute change of 9**. Holding one earlier match
leaves 120 minutes/two appearances and makes that window ineligible. JSON reports
under `outputs/stability/` show qualifying counts, window-specific failures and
absolute-change distributions for passes, dribbles, duels and shots excluding
blocks. See [the stability contract](docs/stability.md) for the API and limitations.
The screen remains a research candidate; real-player analysis stays gated.

## Bounded acquisition

Inspect an explicit request plan without accessing a credential or the network:

```powershell
.\.venv\Scripts\python.exe -m style_xi acquire --plan data/synthetic-plan.json --state data/acquisition --account data/account.json
```

This generated plan uses fictional IDs and is for dry runs only. For actual
acquisition, supply a plan containing at most 50 explicit `calls`, each with
`path`, `parameters` and `scope`. Supported paths are `/matches`,
`/box-score/{matchId}` and `/lineups/{matchId}`. Match parameters are `leagueId`,
`season`, `limit` and `offset`. Scope must include `competition_id`, `season` and `stage`; match-list
scope uses `all_provider_stages` because the endpoint mixes stages.

See [acquisition and recovery](docs/acquisition.md) for the plan and account-state
formats. Only `--live` dispatches uncached calls, using `HIGHLIGHTLY_API_KEY` from
the process environment. Supply credentials through your local secret loader;
never place them in a plan, argument, URL or committed file.

The downloader reserves every attempted request before dispatch. Its persistent
budget is at most 50 calls, including failures, across invocations using the same
state directory. Use a single shared account file for all participating clients,
and provide existing usage ledgers with repeatable `--account-history` options.
It requires a balance observed within five minutes on the same UTC day, accounts
for subsequent known usage, and retains ten daily requests. It never guesses a
quota reset. Unknown current balance stops normal acquisition. A separately
authorized low-level caller can explicitly allow one useful match-list request to
establish fresh quota evidence; the CLI does not enable this exception.

Requests are sequential with a 20-second socket timeout, an 8 MiB response limit,
no automatic retries and no redirect following. HTTP errors, provider errors,
unexpected plans and uncertain interrupted requests stop the run. Successful
responses are cached atomically, with retrieval times, body hashes and nonsecret
request identities. A completed cache hit uses no credential and spends no quota.
Conflicting cached snapshots are retained and require review.

The manual campaign supports an explicit [fixture-specific collection disposition](docs/campaign.md#resume-past-one-quarantined-fixture)
after a cached validation failure. It permits other fixtures to be selected while
the failed fixture stays quarantined and excluded from campaign analysis. Offline
selection needs no credential; live requests retain every existing quota and
integrity check.

Freeze a completed batch with the [evaluation snapshot workflow](docs/evaluation-snapshots.md).
Capture accepts the same explicit collection disposition, preserves the quarantined
fixture and its analytical hold, and verifies later from bundled inputs only.

The runner checkpoints coverage after each response. It records page offsets,
limits, listed match IDs and acquisition state; it detects repeated/empty pages,
duplicate IDs, changed snapshots, inconsistent totals and incomplete pages.
It runs only the supplied calls and does not schedule or expand a harvest.

## Inputs and outputs

`import_cache(input_directory, output_file)` reads JSON response envelopes with
`endpoint`, `status`, `parameters` and `body`. Retrieval time and nonsecret `scope`
can accompany each envelope. Both match-list and box-score responses are needed:
box scores alone do not establish competition, season or stage. New cache envelopes
with `stored_body_sha256` are checked before import. Older envelopes without that
field are accepted as unverified inputs and assigned deterministic snapshot IDs.

The result contains accepted `player_matches`, `excluded_records`, match-level
diagnostics, `sample_aggregates` and `coverage`. Records identify the provider,
competition, season, source stage, match, team stint, player and contributing source
snapshots. Use IDs to join records. Current player metadata is never used to infer
historical club membership.

Only explicit `Regular Season - N` labels map to `regular`; `Final` maps to
`playoff`. Other labels are quarantined for classification. Regular and playoff
aggregates stay separate. A transfer produces separate club rows.

## Validation policy

The core input allowlist is `style_xi.normalize.CORE`: counted passing, dribbling,
duel, shooting, penalty, defending, goalkeeping, goal, assist and foul measures.
New numeric fields never become inputs automatically. Expected/modelled goal and
assist fields, all card fields, ratings and appearance flags are excluded from
analytical records. Model and card interpretations need separate source validation.

Minutes must be finite and nonnegative; counts must be nonnegative integers.
Missing values stay unavailable and quarantine a record. Successful/failed/total
relationships and available displayed percentages are checked at their supplied
precision. Statistics objects and singleton arrays are supported; ambiguous arrays,
duplicate player entries and conflicting response snapshots are quarantined.
Exact repeated snapshots add provenance without adding analytical rows.

Zero minutes with zero core actions is retained as excluded evidence. Zero minutes
with positive core actions requires investigation. Positive minutes without actions
is allowed. Excluded and quarantined rows never contribute to aggregates.

Aggregates sum validated counts and observed minutes within each club stint,
player, season, competition and stage. Ratios use summed successes and attempts;
zero denominators produce JSON `null`. Per-90 values use observed minutes, with no
invented eligibility threshold. They remain **incomplete sample aggregates**.

Coverage reports acquired pages, listed match IDs, missing box scores and gaps.
A complete provider list requires contiguous, consistent pages with unique IDs;
an HTTP 200 or advertised total alone is insufficient. Provider completeness does
not establish independently expected competition coverage or box-score accuracy.

These checks establish structure and internal consistency where possible, not
independent accuracy, complete seasons or a validated playing-style model.
Review [Highlightly's field definitions](https://highlightly.net/football-api/documentation/box-score/)
for the source schema. No project code licence has been selected.

## Data and credits

Football statistics for Style-XⅠ come from [Highlightly](https://highlightly.net/football-api/). I contacted their team to clarify the permissions for this project, and they confirmed that their Basic plan allows collecting and retaining statistics, building player analyses, and displaying statistics and derived comparisons publicly—including at hackathons with prizes.

Thanks to the Highlightly team for providing the API and clarifying these permissions. Raw API responses remain private and aren’t redistributed. Their [terms](https://highlightly.net/terms/) also restrict API resale, pass-through services and competing databases or services.

The demos use invented players and statistics. This permission does not establish
data accuracy, complete coverage, a partnership or endorsement.
