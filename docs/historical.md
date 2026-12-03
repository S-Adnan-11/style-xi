# Historical event adapters

Historical players retain their source person, competition, season, team and
period identity. A current club field does not establish a historical spell.
Provider season IDs remain IDs; the visible `season_label` is stored separately.
Different source spellings under one unchanged ID remain recorded as aliases.
The display label is the shortest supplied spelling, with a lexical tie break.
No source spelling is repaired or used to merge different IDs.

`style_xi.historical` provides offline, in-memory operator adapters. It downloads
nothing, reads no credentials and grants no serving permission. Register a
reviewed derived dataset and its fixed model separately before enabling it in
the app. Public examples and tests use invented data.

## StatsBomb

`import_statsbomb(matches, match_events, lineups, *, snapshot_id, season_label,
period_start, period_end, held_match_ids=())` accepts the exact catalog match list
and dictionaries keyed by match ID. It returns player periods, exclusions and
coverage. Held matches are removed before reading their event or lineup payloads.
Missing files remain missing; duplicate events, cross-team identities and
contradictory match endpoints reject the affected match.
Late video starts, early video ends and suspended-match markers also reject the
match; a complete-looking file cannot fill an unrecorded broadcast segment.

The `statsbomb-period-elapsed-v1` exposure recipe uses both teams' agreeing
`Half End` timestamps for each half. Lineup clocks use a nominal 45-minute
second-half offset; the adapter maps them into elapsed half time and adds the
actual first-half duration. It sums nonoverlapping on-field position intervals,
preserving stoppage time and temporary exits. Whole-second lineup endpoints have
a one-second tolerance when checking subsecond event membership. That tolerance
does not alter minutes or counts. Incomplete intervals, contradictory dismissals
and events outside supported exposure exclude the complete player appearance.
Extra-time periods require another explicit recipe.

`statsbomb-events-v1` contains:

| Feature | Definition |
| --- | --- |
| Passes / 90 | All `Pass` events |
| Forward-pass share | Pass end x > start x, divided by all passes |
| Dribbles / 90 | All `Dribble` events |
| Carries / 90 | Source-provided `Carry` events |
| Key passes / 90 | Passes with `shot_assist: true` |
| Shots / 90 | All `Shot` events, including blocks and penalties |
| Pressures / 90 | All `Pressure` events |
| Interceptions / 90 | All `Interception` events |

Forward-pass share is unavailable if any contributing pass lacks valid endpoints
or the player has no pass attempts. Other absent event types are genuine zero
counts only within a validated, complete acquired match file. Rates use summed
counts and summed elapsed exposure; the UI keeps efficiency/output separate.

Broad positions come from the supplied position intervals. Mixed, missing and
goalkeeper labels remain visible in derivatives and are excluded by the initial
outfield model policy. No majority position or tactical role is inferred.

An operator may explicitly set `allow_mixed_outfield=True` under a separately
reviewed model policy. This permits the literal label **Outfield (mixed
observations)** only when every supplied position is a recognized outfield
observation. Source IDs/names and mixtures remain in the period context. The
label audit includes exposure-excluded appearances, so dropping an appearance
cannot hide a goalkeeper or unknown observation. A missing interval for an
acting player is unknown. Unplayed bench entries do not invent observations.
The default keeps the stricter stable-label behavior.

## Wyscout

`import_wyscout` accepts the exact matches, per-match events, players and teams
tables. It retains match team IDs and never joins spells using `currentTeamId`.
Pass an explicit operator-reviewed `stage_policy` for each source competition and
season. The following invented scope shows its structure:

```python
stage_policy = {"schema_version": 1, "scopes": [
    {"competition_id": 1, "season": 77, "stage": "regular",
     "evidence": "Reviewed source competition-format record"}
]}
```

Missing, unknown and nonregular scopes fail closed. Wyscout's `duration: Regular`
describes match length; it does not establish a regular-season stage. Tournament
or playoff matches cannot acquire that stage from their duration. This source
scope declaration does not approve data or model serving.
The conservative `wyscout-nominal-regulation-v1` recipe supports ordinary
90-minute matches with explicit starting elevens and substitution minutes.
Dismissal exposure and substitutions beyond minute 90 are unavailable; affected
appearances are excluded rather than clipped. Catalog role metadata is a source
label, not match-level tactical evidence.

Its separate `wyscout-events-v1` contract counts Pass, Duel, Ground attacking
duel, Shot and interception-tagged events, key-pass tags and pass direction/cross
shares. Free Kick events remain separate from Pass and Shot events. Ground
attacking duels are not labelled as carries. A partial archive prefix cannot
establish a complete match file or a usable historical dataset.

## Compatibility and rights

`compatibility` rejects different feature definitions or exposure recipes. Even
matching contracts require one compatible fixed transformation; independently
standardized models never share a distance scale. `verified_crosswalk` requires
explicit evidence for every cross-source person link and refuses ambiguous keys.
Names alone are not a crosswalk.

The [Wyscout authors' release](https://figshare.com/collections/Soccer_match_event_dataset/4415000)
and [tutorial](https://github.com/Friends-of-Tracking-Data-FoTD/mapping-match-events-in-Python)
describe 2017/18 five-league data under CC BY 4.0, with attribution to Pappalardo
and colleagues. Check each component's metadata, integrity and coverage before
use. The [StatsBomb repository](https://github.com/hudl/open-data) has its own
research-use agreement and attribution requirements. Neither statistics licence
grants portrait rights. Retain source records, terms and acquisition receipts
outside the source repository; derived app approval is a separate operator step.
