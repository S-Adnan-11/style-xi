"""Offline event adapters with source-specific exposure and feature contracts."""

from collections import Counter, defaultdict
from datetime import date
import math
import re

from .storage import DataError, digest


STATSBOMB_CONTRACT = "statsbomb-events-v1"
STATSBOMB_EXPOSURE = "statsbomb-period-elapsed-v1"
WYSCOUT_CONTRACT = "wyscout-events-v1"
WYSCOUT_EXPOSURE = "wyscout-nominal-regulation-v1"
MIXED_OUTFIELD = "Outfield (mixed observations)"
STATSBOMB_POSITIONS = {
    1: "Goalkeeper", 2: "Right Back", 3: "Right Center Back", 4: "Center Back", 5: "Left Center Back",
    6: "Left Back", 7: "Right Wing Back", 8: "Left Wing Back", 9: "Right Defensive Midfield",
    10: "Center Defensive Midfield", 11: "Left Defensive Midfield", 12: "Right Midfield",
    13: "Right Center Midfield", 14: "Center Midfield", 15: "Left Center Midfield", 16: "Left Midfield",
    17: "Right Wing", 18: "Right Attacking Midfield", 19: "Center Attacking Midfield",
    20: "Left Attacking Midfield", 21: "Left Wing", 22: "Right Center Forward",
    23: "Center Forward", 24: "Left Center Forward", 25: "Secondary Striker",
}
STATSBOMB_FEATURES = {
    "passes_per_90": ("passing", "Pass events, including source-labelled restarts."),
    "forward_pass_share": ("passing", "Pass end x greater than start x / all Pass events; source coordinates."),
    "dribbles_per_90": ("take_ons", "Dribble events, both successful and unsuccessful."),
    "carries_per_90": ("carrying", "Source-provided Carry events, without invented progressive labels."),
    "key_passes_per_90": ("chance_creation", "Pass events with shot_assist true."),
    "shots_per_90": ("shooting", "All Shot events, including blocked shots and penalties."),
    "pressures_per_90": ("pressure", "Pressure events in the supplied event taxonomy."),
    "interceptions_per_90": ("defending", "Interception events, without an outcome restriction."),
}
WYSCOUT_FEATURES = {
    "passes_per_90": ("passing", "Pass events (eventId 8); Free Kick events remain separate."),
    "forward_pass_share": ("passing", "Pass end x greater than start x / all Pass events."),
    "cross_pass_share": ("passing", "Cross subevents (80) / Pass events (8)."),
    "attacking_duels_per_90": ("take_ons", "Ground attacking duel subevents (11), not inferred carries."),
    "duels_per_90": ("contests", "All Duel events (1), with the source's contest representation."),
    "key_passes_per_90": ("chance_creation", "Pass events tagged keyPass (302)."),
    "shots_per_90": ("shooting", "Shot events (10); Free Kick shots and penalties remain separate."),
    "interceptions_per_90": ("defending", "Events carrying interception tag 1401."),
}


def _fail(code):
    raise DataError("historical_" + code)


def _id(value):
    return type(value) is int and value > 0


def _object(value):
    if not isinstance(value, dict):
        _fail("expected_object")
    return value


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        _fail("invalid_date")


def _label(value):
    if not isinstance(value, str) or len(value) > 240 or any(ord(c) < 32 for c in value):
        _fail("invalid_label")
    return value


def _position(position_id):
    if position_id == 1:
        return "Goalkeeper"
    if position_id in range(2, 9):
        return "Defender"
    if position_id in (*range(9, 17), 18, 19, 20):
        return "Midfielder"
    if position_id in (17, 21, 22, 23, 24, 25):
        return "Forward"
    return None


def _timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?", value):
        _fail("invalid_event_clock")
    hour, minute, second = map(float, value.split(":"))
    if hour > 1 or minute >= 60 or second >= 60:
        _fail("invalid_event_clock")
    return hour * 3600 + minute * 60 + second


def _lineup_clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2,3}:\d{2}", value):
        _fail("invalid_lineup_clock")
    minute, second = map(int, value.split(":"))
    if second >= 60:
        _fail("invalid_lineup_clock")
    return minute * 60 + second


def _coordinates(value, width, height):
    return (isinstance(value, list) and len(value) >= 2
            and _number(value[0]) and _number(value[1])
            and 0 <= value[0] <= width and 0 <= value[1] <= height)


def _statsbomb_events(events, team_ids):
    if not isinstance(events, list) or not 1 <= len(events) <= 30000:
        _fail("invalid_events")
    seen, indexes, ends, actors = set(), set(), defaultdict(dict), defaultdict(list)
    for event in events:
        if not isinstance(event, dict):
            _fail("invalid_event")
        eid, index = event.get("id"), event.get("index")
        if not isinstance(eid, str) or not eid or len(eid) > 80 or not _id(index):
            _fail("invalid_event_identity")
        if eid in seen or index in indexes:
            _fail("duplicate_event")
        seen.add(eid)
        indexes.add(index)
        period, team = event.get("period"), _object(event.get("team")).get("id")
        if type(period) is not int or period not in (1, 2):
            _fail("unsupported_extra_time_or_period")
        if not _id(team) or team not in team_ids:
            _fail("event_team_not_in_match")
        sec = _timestamp(event.get("timestamp"))
        kind = _object(event.get("type")).get("name")
        if not isinstance(kind, str) or not kind:
            _fail("invalid_event_type")
        for field, flags in (("half_start", ("late_video_start",)),
                             ("half_end", ("early_video_end", "match_suspended"))):
            marker = event.get(field, {})
            if not isinstance(marker, dict):
                _fail("invalid_video_coverage_marker")
            for flag in flags:
                if flag in marker and type(marker[flag]) is not bool:
                    _fail("invalid_video_coverage_marker")
                if marker.get(flag) is True:
                    _fail("incomplete_video_coverage")
        if kind == "Half End":
            if team in ends[period]:
                _fail("duplicate_half_end")
            ends[period][team] = sec
        if "player" in event:
            player_id = _object(event["player"]).get("id")
            if not _id(player_id):
                _fail("invalid_event_player")
            actors[(team, player_id)].append(event)
    if indexes != set(range(1, len(events) + 1)):
        _fail("noncontiguous_event_indexes")
    durations = {}
    for period in (1, 2):
        if set(ends[period]) != set(team_ids) or len(set(ends[period].values())) != 1:
            _fail("missing_or_conflicting_half_end")
        duration = next(iter(ends[period].values()))
        if not 2400 <= duration <= 4800:
            _fail("unsupported_half_duration")
        durations[period] = duration
    for event in events:
        if _timestamp(event["timestamp"]) > durations[event["period"]] + 0.001:
            _fail("event_after_half_end")
    return durations, actors


def statsbomb_position_evidence(lineups, events):
    """Audit labels before excluding incomplete exposure or action rows.

    Bench entries with no position interval and no player event are unplayed,
    rather than missing position observations. An acting player without intervals
    is unknown. A goalkeeper/unknown observation cannot disappear when a separate
    exposure check excludes that appearance.
    """
    if not isinstance(lineups, list) or not isinstance(events, list):
        _fail("invalid_position_evidence")
    actors = set()
    for event in events:
        event = _object(event)
        if "player" in event:
            tid, pid = _object(event.get("team")).get("id"), _object(event["player"]).get("id")
            if not _id(tid) or not _id(pid):
                _fail("invalid_position_actor_identity")
            actors.add((tid, pid))
    evidence, seen, roster_pairs = {}, set(), set()
    for team in lineups:
        team = _object(team)
        tid = team.get("team_id")
        if not _id(tid) or not isinstance(team.get("lineup"), list):
            _fail("invalid_position_evidence_team")
        for player in team["lineup"]:
            player = _object(player)
            pid = player.get("player_id")
            if not _id(pid) or pid in seen:
                _fail("conflicting_position_evidence_person")
            seen.add(pid)
            roster_pairs.add((tid, pid))
            intervals = player.get("positions")
            record = {"positions": [], "unknown": False}
            if not isinstance(intervals, list):
                record["unknown"] = True
            elif not intervals and (tid, pid) in actors:
                record["unknown"] = True
            elif intervals:
                positions = set()
                for interval in intervals:
                    interval = _object(interval)
                    identifier, name = interval.get("position_id"), interval.get("position")
                    if (type(identifier) is not int or identifier not in STATSBOMB_POSITIONS
                            or name != STATSBOMB_POSITIONS.get(identifier)):
                        record["unknown"] = True
                    if not isinstance(name, str):
                        name = ""
                    _label(name)
                    positions.add((identifier if type(identifier) is int else None, name))
                record["positions"] = [{"position_id": pid, "position": name}
                                       for pid, name in sorted(positions, key=lambda x: (str(x[0]), x[1]))]
            if record["positions"] or record["unknown"]:
                evidence[(tid, pid)] = record
    for tid, pid in actors - roster_pairs:
        evidence.setdefault((tid, pid), {"positions": [], "unknown": False})["unknown"] = True
        for known_team, known_person in roster_pairs:
            if known_person == pid:
                evidence.setdefault((known_team, pid), {"positions": [], "unknown": False})["unknown"] = True
    return evidence


def _elapsed_clock(value, period, durations):
    if type(period) is not int or period not in (1, 2):
        _fail("invalid_lineup_period")
    clock = _lineup_clock(value)
    within_half = clock if period == 1 else clock - 45 * 60
    if not 0 <= within_half <= durations[period] + 1:
        _fail("lineup_clock_outside_half")
    return within_half + (durations[1] if period == 2 else 0)


def statsbomb_exposure(positions, durations):
    """Sum nonoverlapping on-field intervals in elapsed match seconds.

    Source lineup clocks have whole-second precision. Half End timestamps retain
    milliseconds. No action counts, clocks or supplied minutes are corrected.
    """
    if (not isinstance(positions, list) or not isinstance(durations, dict)
            or set(durations) != {1, 2} or not all(_number(v) and v > 0 for v in durations.values())):
        _fail("invalid_position_intervals")
    intervals, labels, raw_positions, source_ids = [], set(), set(), set()
    final = durations[1] + durations[2]
    for entry in positions:
        if not isinstance(entry, dict):
            _fail("invalid_position_interval")
        start = _elapsed_clock(entry.get("from"), entry.get("from_period"), durations)
        if entry.get("to") is None:
            if entry.get("end_reason") != "Final Whistle" or entry.get("to_period") is not None:
                _fail("unclosed_position_interval")
            end = final
        else:
            end = _elapsed_clock(entry["to"], entry.get("to_period"), durations)
        if end < start or end > final + 1:
            _fail("invalid_position_interval_order")
        intervals.append((start, end))
        labels.add(_position(entry.get("position_id")))
        raw_positions.add(_label(entry.get("position", "")))
        if type(entry.get("position_id")) is int:
            source_ids.add(entry["position_id"])
    intervals.sort()
    for prior, current in zip(intervals, intervals[1:]):
        if current[0] < prior[1]:
            _fail("overlapping_position_intervals")
    seconds = math.fsum(end - start for start, end in intervals)
    if seconds > final + 1:
        _fail("exposure_exceeds_match")
    return {"seconds": seconds, "intervals": intervals,
            "position": next(iter(labels)) if len(labels) == 1 else None,
            "observed_positions": sorted(raw_positions), "source_position_ids": sorted(source_ids)}


def _statsbomb_counts(events):
    counts = Counter()
    forward_complete = True
    for event in events:
        kind = event["type"]["name"]
        if kind == "Pass":
            data = event.get("pass")
            if not isinstance(data, dict):
                _fail("pass_payload_missing")
            counts["passes"] += 1
            if data.get("shot_assist") is not None and type(data["shot_assist"]) is not bool:
                _fail("invalid_shot_assist_flag")
            counts["key_passes"] += data.get("shot_assist") is True
            a, b = event.get("location"), data.get("end_location")
            if _coordinates(a, 120, 80) and _coordinates(b, 120, 80):
                counts["forward_passes"] += b[0] > a[0]
            else:
                forward_complete = False
        for event_name, key in (("Dribble", "dribbles"), ("Carry", "carries"),
                                ("Shot", "shots"), ("Pressure", "pressures"),
                                ("Interception", "interceptions")):
            if kind == event_name:
                counts[key] += 1
    return counts, forward_complete


def _dismissals(player, events, exposure, durations):
    cards = player.get("cards")
    if not isinstance(cards, list):
        _fail("player_cards_unavailable")
    lineup_reds = []
    for card in cards:
        if not isinstance(card, dict):
            _fail("invalid_lineup_card")
        if card.get("card_type") in ("Red Card", "Second Yellow"):
            lineup_reds.append(_elapsed_clock(card.get("time"), card.get("period"), durations))
    event_reds = []
    for event in events:
        for field in ("foul_committed", "bad_behaviour"):
            data = event.get(field, {})
            if not isinstance(data, dict):
                _fail("invalid_event_card")
            card = data.get("card", {})
            if not isinstance(card, dict):
                _fail("invalid_event_card")
            if card.get("name") in ("Red Card", "Second Yellow"):
                event_reds.append(_timestamp(event["timestamp"]) + (durations[1] if event["period"] == 2 else 0))
    if (len(lineup_reds) != len(event_reds) or len(lineup_reds) > 1
            or any(abs(a - b) > 1 for a, b in zip(sorted(lineup_reds), sorted(event_reds)))):
        _fail("conflicting_dismissal_evidence")
    if lineup_reds and (not exposure["intervals"]
                        or abs(exposure["intervals"][-1][1] - lineup_reds[0]) > 1):
        _fail("dismissal_exposure_conflict")


def statsbomb_match(match, events, lineups):
    """Validate one regular match and return source-traceable appearances.

    Identity/whole-match failures reject the match. Unavailable individual
    exposure excludes that player's complete appearance, including all actions.
    """
    if not isinstance(match, dict) or not _id(match.get("match_id")):
        _fail("invalid_match_identity")
    stage = _object(match.get("competition_stage"))
    if type(stage.get("id")) is not int or stage["id"] != 1 or stage.get("name") != "Regular Season":
        _fail("unsupported_statsbomb_stage")
    team_list = [_object(match.get(side + "_team")).get(side + "_team_id") for side in ("home", "away")]
    if not all(_id(x) for x in team_list) or team_list[0] == team_list[1]:
        _fail("invalid_match_teams")
    teams = set(team_list)
    durations, actors = _statsbomb_events(events, teams)
    if not isinstance(lineups, list) or len(lineups) != 2:
        _fail("invalid_lineups")
    roster, appearances, exclusions = {}, [], []
    lineup_teams = [_object(t).get("team_id") for t in lineups]
    if not all(_id(x) for x in lineup_teams) or set(lineup_teams) != teams:
        _fail("lineup_team_mismatch")
    for team in lineups:
        tid = team["team_id"]
        if not isinstance(team.get("lineup"), list):
            _fail("invalid_lineup")
        for player in team["lineup"]:
            if not isinstance(player, dict) or not _id(player.get("player_id")):
                _fail("invalid_lineup_player")
            pid = player["player_id"]
            if any(k[1] == pid for k in roster):
                _fail("duplicate_or_conflicting_lineup_player")
            roster[(tid, pid)] = player
    if set(actors) - set(roster):
        _fail("event_player_not_in_lineups")
    starting = [e for e in events if e["type"]["name"] == "Starting XI"]
    if len(starting) != 2 or {e["team"]["id"] for e in starting} != teams:
        _fail("missing_starting_eleven_evidence")
    for event in starting:
        tid = event["team"]["id"]
        lineup = _object(event.get("tactics")).get("lineup")
        if not isinstance(lineup, list) or len(lineup) != 11:
            _fail("invalid_starting_eleven")
        ids = [_object(_object(x).get("player")).get("id") for x in lineup]
        if not all(_id(x) for x in ids) or len(set(ids)) != 11:
            _fail("conflicting_starting_eleven")
        observed = set()
        for (team, pid), player in roster.items():
            if team != tid:
                continue
            intervals = player.get("positions")
            if not isinstance(intervals, list):
                _fail("invalid_position_intervals")
            if any(isinstance(x, dict) and x.get("from") == "00:00" and x.get("from_period") == 1
                   for x in intervals):
                observed.add(pid)
        if observed != set(ids):
            _fail("starting_eleven_lineup_mismatch")
    for (tid, pid), player in sorted(roster.items()):
        try:
            exposure = statsbomb_exposure(player.get("positions"), durations)
            if not exposure["intervals"]:
                if actors.get((tid, pid)):
                    _fail("actor_without_exposure")
                continue
            if exposure["seconds"] <= 0:
                _fail("nonpositive_exposure")
            player_events = actors.get((tid, pid), [])
            _dismissals(player, player_events, exposure, durations)
            for event in player_events:
                sec = _timestamp(event["timestamp"]) + (durations[1] if event["period"] == 2 else 0)
                # Whole-second lineup endpoints can straddle subsecond events.
                if not any(start - 1 <= sec <= end + 1 for start, end in exposure["intervals"]):
                    _fail("actor_outside_position_intervals")
            counts, forward_complete = _statsbomb_counts(player_events)
            appearances.append({"team_id": tid, "player_id": pid,
                                "player_name": _label(player.get("player_name", "")),
                                "team_name": _label(next(t["team_name"] for t in lineups if t["team_id"] == tid)),
                                "minutes": exposure["seconds"] / 60,
                                "position": exposure["position"],
                                "observed_positions": exposure["observed_positions"],
                                "source_position_ids": exposure["source_position_ids"],
                                "counts": dict(counts), "forward_complete": forward_complete,
                                "exposure_intervals_seconds": exposure["intervals"]})
        except DataError as error:
            exclusions.append({"match_id": match["match_id"], "team_id": tid,
                               "player_id": pid, "reason": str(error)})
    return {"appearances": appearances, "exclusions": exclusions,
            "duration_seconds": durations, "event_count": len(events)}


def _rates(counts, minutes, registry):
    values = {}
    for key in registry:
        if key.endswith("_per_90"):
            values[key] = 90 * counts[key[:-7]] / minutes
    return values


def _build_periods(groups, exclusions, *, snapshot_id, season_label, period_start, period_end,
                   provider, contract, exposure_recipe, registry, competition_names,
                   position_evidence=None, allow_mixed_outfield=False):
    from .periods import make_period

    excluded = Counter(tuple(x.get(k) for k in ("competition_id", "season", "team_id", "player_id"))
                       for x in exclusions)
    periods = []
    for key, rows in sorted(groups.items()):
        competition, season, tid, pid = key
        counts = Counter()
        for row in rows:
            counts.update(row["counts"])
        minutes = math.fsum(row["minutes"] for row in rows)
        positions = {row["position"] for row in rows}
        position = next(iter(positions)) if len(positions) == 1 else None
        evidence = position_evidence.get(key) if position_evidence is not None else None
        if evidence is not None:
            source_broad = {_position(x["position_id"]) for x in evidence["positions"]}
            if evidence["unknown"] or not source_broad or None in source_broad:
                position = None
            elif source_broad == {"Goalkeeper"}:
                position = "Goalkeeper"
            elif "Goalkeeper" in source_broad:
                position = None
            elif len(source_broad) == 1:
                position = next(iter(source_broad))
            else:
                position = MIXED_OUTFIELD if allow_mixed_outfield else None
        names = {row["player_name"] for row in rows}
        clubs = {row["team_name"] for row in rows}
        # Source IDs establish identity. Keep every observed spelling and choose
        # one supplied label deterministically, without rewriting source text.
        player_name = min(names, key=lambda x: (len(x), x))
        team_name = min(clubs, key=lambda x: (len(x), x))
        features = _rates(counts, minutes, registry)
        features["forward_pass_share"] = (counts["forward_passes"] / counts["passes"]
                                          if counts["passes"] and all(r["forward_complete"] for r in rows) else None)
        if "cross_pass_share" in registry:
            features["cross_pass_share"] = counts["cross_passes"] / counts["passes"] if counts["passes"] else None
        periods.append(make_period(
            {"provider": provider, "competition_id": competition, "season": season,
             "stage": "regular", "team_id": tid, "player_id": pid},
            period_start=period_start, period_end=period_end, spell_id="season",
            player_name=player_name, team_name=team_name,
            competition_name=competition_names.get(competition, str(competition)),
            season_label=season_label, position=position,
            minutes=minutes, appearances=len(rows), feature_contract=contract, features=features,
            source_matches=sorted(row["match_id"] for row in rows), source_snapshot_ids=[snapshot_id],
            coverage={"scope": "acquired_accepted_match_subset", "accepted_appearances": len(rows),
                      "excluded_appearances": excluded[key], "full_season": False},
            context={"counts": dict(counts), "exposure_recipe": exposure_recipe,
                     "source_player_labels": sorted(names), "source_team_labels": sorted(clubs),
                     "observed_positions": sorted({p for r in rows for p in r["observed_positions"]}),
                     "source_position_evidence": evidence,
                     "source_position_ids": (sorted({x["position_id"] for x in evidence["positions"]
                                                     if type(x["position_id"]) is int}) if evidence is not None
                                             else sorted({i for r in rows for i in r.get("source_position_ids", [])})),
                     "position_policy": ("known_outfield_mixed_explicit_v2" if allow_mixed_outfield
                                         else "stable_broad_source_label_no_majority_assignment"),
                     "limitation": "Statistical activity in accepted acquired matches; not ability or tactical role."}))
    return periods


def import_statsbomb(matches, match_events, lineups, *, snapshot_id, season_label,
                     period_start, period_end, held_match_ids=(), allow_mixed_outfield=False):
    """Aggregate a pinned StatsBomb catalog subset into player/club periods.

    This is an operator-only in-memory adapter. It fetches no URLs and does not
    establish permission to serve a dataset or compare different source contracts.
    """
    start, end = _day(period_start), _day(period_end)
    if type(allow_mixed_outfield) is not bool:
        _fail("mixed_position_policy_requires_boolean")
    if start > end or not isinstance(matches, list) or len(matches) > 10000:
        _fail("invalid_period_or_matches")
    if not isinstance(match_events, dict) or not isinstance(lineups, dict):
        _fail("invalid_match_payloads")
    holds = set(held_match_ids)
    if not all(_id(x) for x in holds):
        _fail("invalid_holds")
    groups, exclusions, seen, competitions = defaultdict(list), [], set(), {}
    label_evidence = {}
    accepted_matches, held, missing, outside = [], [], [], []
    for match in matches:
        if not isinstance(match, dict) or not _id(match.get("match_id")):
            _fail("invalid_match_identity")
        mid = match["match_id"]
        if mid in seen:
            _fail("duplicate_match")
        seen.add(mid)
        if mid in holds:
            held.append(mid)
            continue
        day = _day(match.get("match_date"))
        if not start <= day <= end:
            outside.append(mid)
            continue
        if mid not in match_events or mid not in lineups:
            missing.append(mid)
            continue
        competition = _object(match.get("competition")).get("competition_id")
        season = _object(match.get("season")).get("season_id")
        if not _id(competition) or not _id(season):
            _fail("missing_competition_or_season_identity")
        # Preserve provider season ID; the visible label is a separate field.
        competitions[competition] = _label(match["competition"].get("competition_name", ""))
        try:
            observed = statsbomb_position_evidence(lineups[mid], match_events[mid])
            for (tid, pid), value in observed.items():
                key = (competition, season, tid, pid)
                prior = label_evidence.setdefault(key, {"positions": [], "unknown": False})
                prior["unknown"] |= value["unknown"]
                existing = {(x["position_id"], x["position"]) for x in prior["positions"]}
                existing.update((x["position_id"], x["position"]) for x in value["positions"])
                prior["positions"] = [{"position_id": identifier, "position": name}
                                      for identifier, name in sorted(existing, key=lambda x: (str(x[0]), x[1]))]
            result = statsbomb_match(match, match_events[mid], lineups[mid])
        except DataError as error:
            exclusions.append({"match_id": mid, "competition_id": competition, "season": season,
                               "reason": str(error), "scope": "whole_match"})
            continue
        exclusions.extend({**record, "competition_id": competition, "season": season}
                          for record in result["exclusions"])
        accepted_matches.append(mid)
        for row in result["appearances"]:
            row["match_id"] = mid
            groups[(competition, season, row["team_id"], row["player_id"])].append(row)
    if set(match_events) - seen or set(lineups) - seen:
        _fail("payload_outside_catalog")
    periods = _build_periods(groups, exclusions, snapshot_id=snapshot_id, season_label=season_label,
                            period_start=start, period_end=end, provider="statsbomb",
                            contract=STATSBOMB_CONTRACT, exposure_recipe=STATSBOMB_EXPOSURE,
                            registry=STATSBOMB_FEATURES, competition_names=competitions,
                            position_evidence=label_evidence, allow_mixed_outfield=allow_mixed_outfield)
    return {"schema_version": 1, "provider": "statsbomb", "feature_contract": STATSBOMB_CONTRACT,
            "snapshot_id": snapshot_id, "periods": periods, "exclusions": exclusions,
            "coverage": {"catalog_matches": len(matches), "accepted_matches": sorted(accepted_matches),
                         "held_matches": sorted(held), "missing_payload_matches": sorted(missing),
                         "outside_period_matches": sorted(outside), "complete_season_claim": False}}


def compatibility(reference, target):
    """Source definitions and exposure must agree before one fixed model can apply."""
    if reference.get("feature_contract") != target.get("feature_contract"):
        return {"compatible": False, "reason": "Different source feature definitions; cross-source distance unavailable."}
    a = reference.get("context", {}).get("exposure_recipe")
    b = target.get("context", {}).get("exposure_recipe")
    if not a or a != b:
        return {"compatible": False, "reason": "Different or unavailable exposure conventions."}
    return {"compatible": True, "reason": "One compatible fixed model is still required."}


def _wyscout_counts(events):
    counts, complete = Counter(), True
    for event in events:
        kind, sub = event.get("eventId"), event.get("subEventId")
        if type(kind) is not int or kind not in range(1, 11) or not _id(sub):
            _fail("invalid_wyscout_event_type")
        tags = event.get("tags")
        if not isinstance(tags, list) or any(not isinstance(t, dict) or not _id(t.get("id")) for t in tags):
            _fail("invalid_wyscout_tags")
        tag_ids = {t["id"] for t in tags}
        if kind == 8:
            counts["passes"] += 1
            counts["cross_passes"] += sub == 80
            counts["key_passes"] += 302 in tag_ids
            positions = event.get("positions")
            if (isinstance(positions, list) and len(positions) == 2
                    and all(isinstance(p, dict) and _coordinates([p.get("x"), p.get("y")], 100, 100)
                            for p in positions)):
                counts["forward_passes"] += positions[1]["x"] > positions[0]["x"]
            else:
                complete = False
        counts["duels"] += kind == 1
        counts["attacking_duels"] += kind == 1 and sub == 11
        counts["shots"] += kind == 10
        counts["interceptions"] += 1401 in tag_ids
    return dict(counts), complete


def wyscout_match(match, events, players, teams):
    """Use explicit nominal regulation exposure for well-formed Wyscout lineups.

    Dismissals and substitutions beyond minute 90 have no supported exposure in
    this recipe. Their complete player appearances are excluded, never clipped.
    Supplied starter/substitution data are retained by the caller's frozen input.
    """
    if (not isinstance(match, dict) or not _id(match.get("wyId"))
            or match.get("duration") != "Regular" or match.get("status") != "Played"):
        _fail("unsupported_wyscout_match")
    team_data = match.get("teamsData")
    if not isinstance(team_data, dict) or len(team_data) != 2:
        _fail("invalid_wyscout_teams")
    roster, active, exposure, excluded = {}, {}, {}, {}
    for source_team_key, value in team_data.items():
        _object(value)
        tid = value.get("teamId")
        formation = value.get("formation")
        if not _id(tid) or str(tid) != source_team_key or tid not in teams or not isinstance(formation, dict):
            _fail("missing_wyscout_team_or_formation")
        if not isinstance(formation.get("lineup"), list) or len(formation["lineup"]) != 11:
            _fail("invalid_wyscout_starting_lineup")
        for kind in ("lineup", "bench"):
            if not isinstance(formation.get(kind), list):
                _fail("invalid_wyscout_roster")
            for entry in formation[kind]:
                entry = _object(entry)
                pid = entry.get("playerId")
                if not _id(pid) or pid not in players or any(k[1] == pid for k in roster):
                    _fail("invalid_or_conflicting_wyscout_player")
                roster[(tid, pid)] = entry
                if kind == "lineup":
                    active[(tid, pid)] = 0
                red = entry.get("redCards")
                if ((type(red) is int and 0 <= red <= 10)
                        or isinstance(red, str) and re.fullmatch(r"[0-9]{1,2}", red)):
                    dismissed = int(red) > 0
                else:
                    excluded[(tid, pid)] = "historical_wyscout_dismissal_status_unavailable"
                    dismissed = False
                if dismissed:
                    excluded[(tid, pid)] = "historical_wyscout_dismissal_exposure_unavailable"
        substitutions = formation.get("substitutions")
        if not isinstance(substitutions, list):
            _fail("wyscout_substitutions_unavailable")
        previous = -1
        for sub in substitutions:
            if not isinstance(sub, dict):
                _fail("invalid_wyscout_substitution")
            incoming, outgoing, minute = sub.get("playerIn"), sub.get("playerOut"), sub.get("minute")
            a, b = (tid, incoming), (tid, outgoing)
            if (not _id(incoming) or not _id(outgoing) or type(minute) is not int or minute < previous
                    or minute < 0 or a not in roster or b not in active or a in active):
                _fail("conflicting_wyscout_substitution")
            previous = minute
            if minute > 90:
                excluded[a] = excluded[b] = "historical_wyscout_added_time_substitution_unavailable"
            exposure[b] = minute - active.pop(b)
            active[a] = minute
    for key, start in active.items():
        exposure[key] = 90 - start
    seen, by_player = set(), defaultdict(list)
    if not isinstance(events, list) or not events:
        _fail("wyscout_events_unavailable")
    for event in events:
        if (not isinstance(event, dict) or not _id(event.get("id"))
                or event.get("matchId") != match["wyId"] or event.get("matchPeriod") not in ("1H", "2H")
                or not _number(event.get("eventSec")) or event["eventSec"] < 0):
            _fail("invalid_wyscout_event")
        if event["id"] in seen:
            _fail("duplicate_event")
        seen.add(event["id"])
        pid, tid = event.get("playerId"), event.get("teamId")
        if pid == 0:
            continue  # Unassigned source events never become invented players.
        if (tid, pid) not in roster:
            _fail("wyscout_event_player_not_in_roster")
        by_player[(tid, pid)].append(event)
    appearances = []
    for key, minutes in sorted(exposure.items()):
        tid, pid = key
        if key in excluded:
            continue
        if minutes <= 0:
            excluded[key] = "historical_nonpositive_exposure"
            continue
        counts, complete = _wyscout_counts(by_player[key])
        player = players[pid]
        role = player.get("role", {}).get("code2")
        appearances.append({"team_id": tid, "player_id": pid,
                            "player_name": _label(player.get("shortName", "")),
                            "team_name": _label(teams[tid].get("name", "")), "minutes": minutes,
                            "position": {"GK": "Goalkeeper", "DF": "Defender", "MD": "Midfielder", "FW": "Forward"}.get(role),
                            "observed_positions": [_label(player.get("role", {}).get("name", "Unknown"))],
                            "counts": counts, "forward_complete": complete})
    return {"appearances": appearances,
            "exclusions": [{"match_id": match["wyId"], "team_id": key[0], "player_id": key[1], "reason": reason}
                           for key, reason in sorted(excluded.items())], "event_count": len(events)}


def _wyscout_regular_stage_policy(value):
    if value is None:
        _fail("wyscout_regular_stage_policy_required")
    if (not isinstance(value, dict) or set(value) != {"schema_version", "scopes"}
            or type(value["schema_version"]) is not int or value["schema_version"] != 1
            or not isinstance(value["scopes"], list) or not 1 <= len(value["scopes"]) <= 1000):
        _fail("invalid_wyscout_stage_policy")
    scopes = {}
    for entry in value["scopes"]:
        if (not isinstance(entry, dict)
                or set(entry) != {"competition_id", "season", "stage", "evidence"}
                or not _id(entry["competition_id"]) or not _id(entry["season"])
                or not isinstance(entry["evidence"], str) or not entry["evidence"].strip()):
            _fail("invalid_wyscout_stage_policy")
        _label(entry["evidence"])
        if entry["stage"] != "regular":
            _fail("unsupported_wyscout_stage_policy")
        key = (entry["competition_id"], entry["season"])
        if key in scopes:
            _fail("duplicate_wyscout_stage_policy_scope")
        scopes[key] = entry
    return scopes


def import_wyscout(matches, match_events, players, teams, *, snapshot_id, season_label,
                   period_start, period_end, held_match_ids=(), stage_policy=None):
    """Convert exact Wyscout event files without using currentTeamId as a spell."""
    start, end = _day(period_start), _day(period_end)
    if start > end or not isinstance(matches, list) or not isinstance(match_events, dict):
        _fail("invalid_wyscout_input")
    stage_scopes = _wyscout_regular_stage_policy(stage_policy)
    indexes = []
    for table in (players, teams):
        if not isinstance(table, list):
            _fail("invalid_wyscout_metadata")
        index = {}
        for row in table:
            if not isinstance(row, dict) or not _id(row.get("wyId")) or row["wyId"] in index:
                _fail("duplicate_or_invalid_wyscout_metadata")
            index[row["wyId"]] = row
        indexes.append(index)
    player_index, team_index = indexes
    holds = set(held_match_ids)
    if not all(_id(x) for x in holds):
        _fail("invalid_holds")
    seen, groups, exclusions, accepted, missing, held = set(), defaultdict(list), [], [], [], []
    for match in matches:
        if not isinstance(match, dict) or not _id(match.get("wyId")) or match["wyId"] in seen:
            _fail("duplicate_or_invalid_wyscout_match")
        mid = match["wyId"]
        seen.add(mid)
        if mid in holds:
            held.append(mid)
            continue
        day = _day(str(match.get("dateutc", "")).split(" ")[0])
        if not start <= day <= end:
            continue
        if mid not in match_events:
            missing.append(mid)
            continue
        competition, season = match.get("competitionId"), match.get("seasonId")
        if not _id(competition) or not _id(season):
            _fail("missing_competition_or_season_identity")
        if (competition, season) not in stage_scopes:
            _fail("unreviewed_wyscout_regular_stage_scope")
        try:
            result = wyscout_match(match, match_events[mid], player_index, team_index)
        except DataError as error:
            exclusions.append({"match_id": mid, "competition_id": competition, "season": season,
                               "reason": str(error), "scope": "whole_match"})
            continue
        exclusions.extend({**record, "competition_id": competition, "season": season}
                          for record in result["exclusions"])
        accepted.append(mid)
        for row in result["appearances"]:
            row["match_id"] = mid
            groups[(competition, season, row["team_id"], row["player_id"])].append(row)
    if set(match_events) - seen:
        _fail("payload_outside_catalog")
    periods = _build_periods(groups, exclusions, snapshot_id=snapshot_id, season_label=season_label,
                            period_start=start, period_end=end, provider="wyscout", contract=WYSCOUT_CONTRACT,
                            exposure_recipe=WYSCOUT_EXPOSURE, registry=WYSCOUT_FEATURES, competition_names={})
    policy_digest = digest(stage_policy)
    for period in periods:
        period["context"]["stage_policy_sha256"] = policy_digest
        period["context"]["stage_policy_scope"] = {
            "competition_id": period["identity"]["competition_id"],
            "season": period["identity"]["season"], "stage": "regular"}
    return {"schema_version": 1, "provider": "wyscout", "feature_contract": WYSCOUT_CONTRACT,
            "snapshot_id": snapshot_id, "periods": periods, "exclusions": exclusions,
            "stage_policy_sha256": policy_digest,
            "coverage": {"catalog_matches": len(matches), "accepted_matches": sorted(accepted),
                         "held_matches": sorted(held), "missing_payload_matches": sorted(missing),
                         "complete_season_claim": False}}


def verified_crosswalk(rows):
    """Build explicit source-person links; a name match is never evidence."""
    if not isinstance(rows, list) or len(rows) > 100000:
        _fail("invalid_person_crosswalk")
    result = {}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"provider", "player_id", "person_id", "evidence"}
                or not isinstance(row["provider"], str) or not row["provider"]
                or not _id(row["player_id"]) or not isinstance(row["person_id"], str)
                or not row["person_id"] or not isinstance(row["evidence"], str) or not row["evidence"]):
            _fail("unverified_person_crosswalk")
        if (not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", row["provider"])
                or len(row["person_id"]) > 128 or len(row["evidence"]) > 2000
                or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in row["person_id"] + row["evidence"])):
            _fail("invalid_person_crosswalk")
        key = (row["provider"], row["player_id"])
        if key in result:
            _fail("ambiguous_person_crosswalk")
        result[key] = row["person_id"]
    return result
