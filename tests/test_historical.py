"""Invented event fixtures; no downloaded player data is used."""

from copy import deepcopy
import unittest

from style_xi.historical import (compatibility, import_statsbomb, statsbomb_exposure,
                                 import_wyscout, MIXED_OUTFIELD, statsbomb_match, verified_crosswalk, wyscout_match)
from style_xi.storage import DataError


def fixture():
    match = {"match_id": 100, "match_date": "2015-09-10",
             "competition_stage": {"id": 1, "name": "Regular Season"},
             "home_team": {"home_team_id": 10}, "away_team": {"away_team_id": 20},
             "competition": {"competition_id": 7, "competition_name": "Invented League"},
             "season": {"season_id": 27, "season_name": "2015/2016"}}
    lineups, events = [], []
    for tid, first in ((10, 1000), (20, 2000)):
        players = [{"player_id": first + i, "player_name": f"Invented Player {first+i}", "cards": [],
                    "positions": [{"position_id": 14, "position": "Center Midfield", "from": "00:00",
                                   "from_period": 1, "to": None, "to_period": None,
                                   "start_reason": "Starting XI", "end_reason": "Final Whistle"}]}
                   for i in range(11)]
        lineups.append({"team_id": tid, "team_name": f"Invented Club {tid}", "lineup": players})
        events.append({"type": {"name": "Starting XI"}, "period": 1, "timestamp": "00:00:00.000",
                       "team": {"id": tid}, "tactics": {"lineup": [{"player": {"id": p["player_id"]}}
                                                                   for p in players]}})
    events.extend([
        {"type": {"name": "Pass"}, "period": 1, "timestamp": "00:01:00.000", "team": {"id": 10},
         "player": {"id": 1000}, "location": [20, 30],
         "pass": {"end_location": [60, 30], "shot_assist": True}},
        {"type": {"name": "Shot"}, "period": 2, "timestamp": "00:05:00.000", "team": {"id": 10},
         "player": {"id": 1000}, "shot": {"outcome": {"name": "Blocked"}}},
        {"type": {"name": "Carry"}, "period": 2, "timestamp": "00:06:00.000", "team": {"id": 10},
         "player": {"id": 1000}},
    ])
    for period, end in ((1, "00:46:30.000"), (2, "00:47:00.000")):
        for tid in (10, 20):
            events.append({"type": {"name": "Half End"}, "period": period, "timestamp": end,
                           "team": {"id": tid}})
    for index, event in enumerate(events, 1):
        event["id"], event["index"] = f"invented-event-{index}", index
    return match, events, lineups


def wyscout_fixture():
    players, teams, team_data = [], [], {}
    for tid, first in ((10, 1000), (20, 2000)):
        lineup = [{"playerId": first + i, "redCards": "0"} for i in range(11)]
        bench = [{"playerId": first + 11, "redCards": "0"}]
        team_data[str(tid)] = {"teamId": tid, "formation": {"lineup": lineup, "bench": bench,
                                                               "substitutions": []}}
        teams.append({"wyId": tid, "name": f"Invented Club {tid}"})
        players.extend({"wyId": first + i, "shortName": f"Invented Player {first+i}",
                        "currentTeamId": 9999, "role": {"code2": "MD", "name": "Midfielder"}}
                       for i in range(12))
    match = {"wyId": 100, "dateutc": "2017-09-10 14:00:00", "duration": "Regular", "status": "Played",
             "competitionId": 1, "seasonId": 77, "teamsData": team_data}
    events = [{"id": 1, "matchId": 100, "teamId": 10, "playerId": 1000,
               "matchPeriod": "1H", "eventSec": 60, "eventId": 8, "subEventId": 80,
               "tags": [{"id": 302}], "positions": [{"x": 20, "y": 30}, {"x": 60, "y": 30}]}]
    return match, events, players, teams


def wyscout_stage_policy(competition=1, season=77, stage="regular"):
    return {"schema_version": 1, "scopes": [
        {"competition_id": competition, "season": season, "stage": stage,
         "evidence": "Invented competition format review"}]}


class HistoricalTests(unittest.TestCase):
    def test_elapsed_exposure_includes_both_halves_added_time(self):
        m, e, l = fixture()
        row = statsbomb_match(m, e, l)["appearances"][0]
        self.assertEqual(row["minutes"], 93.5)
        self.assertEqual(row["counts"]["shots"], 1)
        self.assertEqual(row["counts"]["key_passes"], 1)
        self.assertEqual(row["counts"]["forward_passes"], 1)

    def test_second_half_clock_maps_after_actual_first_half(self):
        positions = [{"from": "70:00", "from_period": 2, "to": None, "to_period": None,
                      "end_reason": "Final Whistle", "position_id": 23, "position": "Center Forward"}]
        self.assertEqual(statsbomb_exposure(positions, {1: 2790, 2: 2820})["seconds"], 22 * 60)

    def test_temporary_off_on_gap_removed(self):
        positions = [{"from": "00:00", "from_period": 1, "to": "60:00", "to_period": 2,
                      "end_reason": "Player Off", "position_id": 14, "position": "Center Midfield"},
                     {"from": "63:00", "from_period": 2, "to": None, "to_period": None,
                      "end_reason": "Final Whistle", "position_id": 14, "position": "Center Midfield"}]
        self.assertEqual(statsbomb_exposure(positions, {1: 2790, 2: 2820})["seconds"], 90.5 * 60)

    def test_overlapping_intervals_rejected(self):
        entry = fixture()[2][0]["lineup"][0]["positions"][0]
        with self.assertRaisesRegex(DataError, "overlapping"):
            statsbomb_exposure([entry, entry], {1: 2790, 2: 2820})

    def test_unclosed_interval_is_not_assumed_final_whistle(self):
        entry = deepcopy(fixture()[2][0]["lineup"][0]["positions"][0])
        entry["end_reason"] = "Unknown"
        with self.assertRaisesRegex(DataError, "unclosed"):
            statsbomb_exposure([entry], {1: 2790, 2: 2820})

    def test_mixed_position_retained_as_unavailable(self):
        a = {"from": "00:00", "from_period": 1, "to": "45:00", "to_period": 2,
             "end_reason": "Tactical Shift", "position_id": 2, "position": "Right Back"}
        b = {"from": "45:00", "from_period": 2, "to": None, "to_period": None,
             "end_reason": "Final Whistle", "position_id": 14, "position": "Center Midfield"}
        self.assertIsNone(statsbomb_exposure([a, b], {1: 2790, 2: 2820})["position"])

    def test_missing_half_end_rejects_match(self):
        m, e, l = fixture()
        e.pop()
        with self.assertRaisesRegex(DataError, "half_end"):
            statsbomb_match(m, e, l)

    def test_incomplete_video_markers_reject_full_match(self):
        for field, flag in (("half_start", "late_video_start"), ("half_end", "early_video_end"),
                            ("half_end", "match_suspended")):
            with self.subTest(flag=flag):
                m, e, l = fixture()
                e[0][field] = {flag: True}
                with self.assertRaisesRegex(DataError, "incomplete_video_coverage"):
                    statsbomb_match(m, e, l)

    def test_conflicting_half_end_rejects_match(self):
        m, e, l = fixture()
        e[-1]["timestamp"] = "00:48:00.000"
        with self.assertRaisesRegex(DataError, "half_end"):
            statsbomb_match(m, e, l)

    def test_duplicate_event_rejects_match(self):
        m, e, l = fixture()
        e.append(deepcopy(e[0]))
        with self.assertRaisesRegex(DataError, "duplicate_event"):
            statsbomb_match(m, e, l)

    def test_gap_in_event_indexes_rejects_match(self):
        m, e, l = fixture()
        e[2]["index"] = 50
        with self.assertRaisesRegex(DataError, "indexes"):
            statsbomb_match(m, e, l)

    def test_unknown_actor_rejects_both_teams(self):
        m, e, l = fixture()
        e[2]["player"]["id"] = 99999
        with self.assertRaisesRegex(DataError, "not_in_lineups"):
            statsbomb_match(m, e, l)

    def test_cross_team_duplicate_player_rejects_match(self):
        m, e, l = fixture()
        l[1]["lineup"][0]["player_id"] = 1000
        with self.assertRaisesRegex(DataError, "conflicting_lineup"):
            statsbomb_match(m, e, l)

    def test_extra_time_not_mixed_with_regular(self):
        m, e, l = fixture()
        e[-1]["period"] = 3
        with self.assertRaisesRegex(DataError, "extra_time"):
            statsbomb_match(m, e, l)

    def test_playoff_or_unknown_stage_is_not_regular(self):
        for value in ({"id": 28, "name": "Play-offs"}, {"id": 999, "name": "Unknown"},
                      {"id": True, "name": "Regular Season"}):
            m, e, l = fixture()
            m["competition_stage"] = value
            with self.assertRaisesRegex(DataError, "stage"):
                statsbomb_match(m, e, l)

    def test_invalid_nested_object_has_bounded_error(self):
        m, e, l = fixture()
        e[0]["team"] = None
        with self.assertRaises(DataError):
            statsbomb_match(m, e, l)

    def test_starting_eleven_agrees_with_position_intervals(self):
        m, e, l = fixture()
        e[0]["tactics"]["lineup"][0]["player"]["id"] = 5000
        with self.assertRaisesRegex(DataError, "starting_eleven_lineup"):
            statsbomb_match(m, e, l)

    def test_missing_coordinates_remain_unavailable(self):
        m, e, l = fixture()
        del e[2]["pass"]["end_location"]
        row = statsbomb_match(m, e, l)["appearances"][0]
        self.assertFalse(row["forward_complete"])
        self.assertEqual(row["counts"]["passes"], 1)

    def test_zero_actions_do_not_mean_missing_exposure(self):
        m, e, l = fixture()
        row = statsbomb_match(m, e, l)["appearances"][-1]
        self.assertEqual(row["minutes"], 93.5)
        self.assertEqual(row["counts"], {})

    def test_dismissal_must_agree_with_exposure(self):
        m, e, l = fixture()
        l[0]["lineup"][0]["cards"] = [{"card_type": "Red Card", "time": "70:00", "period": 2}]
        result = statsbomb_match(m, e, l)
        self.assertEqual(len(result["appearances"]), 21)
        self.assertEqual(result["exclusions"][0]["reason"], "historical_conflicting_dismissal_evidence")

    def test_event_outside_exposure_excludes_entire_player_appearance(self):
        m, e, l = fixture()
        l[0]["lineup"][0]["positions"][0].update(to="45:00", to_period=2, end_reason="Substitution - Off (Tactical)")
        result = statsbomb_match(m, e, l)
        self.assertFalse(any(x["player_id"] == 1000 for x in result["appearances"]))
        self.assertIn("outside_position_intervals", result["exclusions"][0]["reason"])

    def test_complete_period_preserves_provider_season_identity(self):
        m, e, l = fixture()
        result = import_statsbomb([m], {100: e}, {100: l}, snapshot_id="snapshot:invented",
                                 season_label="2015/16", period_start="2015-07-01", period_end="2016-06-30")
        row = result["periods"][0]
        self.assertEqual(row["identity"]["season"], 27)
        self.assertEqual(row["person_id"], "statsbomb:1000")
        self.assertEqual(row["source_matches"], [100])
        self.assertAlmostEqual(row["features"]["passes_per_90"], 90 / 93.5)
        self.assertEqual(row["features"]["forward_pass_share"], 1)

    def test_holds_applied_before_malformed_payloads(self):
        m, _, _ = fixture()
        result = import_statsbomb([m], {100: None}, {100: None}, snapshot_id="snapshot:invented",
                                 season_label="2015/16", period_start="2015-07-01", period_end="2016-06-30",
                                 held_match_ids=[100])
        self.assertEqual(result["periods"], [])
        self.assertEqual(result["coverage"]["held_matches"], [100])

    def test_missing_event_file_is_not_zero_activity(self):
        m, _, l = fixture()
        result = import_statsbomb([m], {}, {100: l}, snapshot_id="snapshot:invented",
                                 season_label="2015/16", period_start="2015-07-01", period_end="2016-06-30")
        self.assertEqual(result["periods"], [])
        self.assertEqual(result["coverage"]["missing_payload_matches"], [100])

    def test_cross_source_mapping_rejected(self):
        self.assertFalse(compatibility({"feature_contract": "statsbomb-events-v1"},
                                       {"feature_contract": "highlightly-box-v1"})["compatible"])

    def test_exposure_recipe_is_part_of_compatibility(self):
        a = {"feature_contract": "same", "context": {"exposure_recipe": "elapsed"}}
        b = {"feature_contract": "same", "context": {"exposure_recipe": "nominal"}}
        self.assertFalse(compatibility(a, b)["compatible"])

    def test_crosswalk_needs_explicit_evidence(self):
        with self.assertRaises(DataError):
            verified_crosswalk([{"provider": "a", "player_id": 1, "person_id": "same", "evidence": ""}])
        row = {"provider": "a", "player_id": 1, "person_id": "same", "evidence": "verified-document-id"}
        with self.assertRaisesRegex(DataError, "ambiguous"):
            verified_crosswalk([row, row])
        self.assertEqual(verified_crosswalk([row]), {("a", 1): "same"})

    def test_wyscout_refuses_missing_or_unsupported_exposure(self):
        with self.assertRaisesRegex(DataError, "unsupported_wyscout"):
            wyscout_match({"wyId": 1, "duration": "ExtraTime", "status": "Played"}, [], {}, {})

    def test_wyscout_uses_match_team_not_current_club(self):
        m, e, p, t = wyscout_fixture()
        result = import_wyscout([m], {100: e}, p, t, snapshot_id="snapshot:invented",
                                season_label="2017/18", period_start="2017-07-01", period_end="2018-06-30",
                                stage_policy=wyscout_stage_policy())
        row = result["periods"][0]
        self.assertEqual(row["identity"]["team_id"], 10)
        self.assertEqual(row["identity"]["season"], 77)
        self.assertEqual(row["minutes"], 90)
        self.assertEqual(row["features"]["cross_pass_share"], 1)
        self.assertEqual(row["features"]["key_passes_per_90"], 1)
        self.assertEqual(row["identity"]["stage"], "regular")
        self.assertEqual(row["context"]["stage_policy_scope"],
                         {"competition_id": 1, "season": 77, "stage": "regular"})
        self.assertEqual(len(row["context"]["stage_policy_sha256"]), 64)

    def test_wyscout_added_time_substitution_is_not_clipped(self):
        m, e, p, t = wyscout_fixture()
        m["teamsData"]["10"]["formation"]["substitutions"] = [
            {"playerIn": 1011, "playerOut": 1000, "minute": 94}]
        result = wyscout_match(m, e, {x["wyId"]: x for x in p}, {x["wyId"]: x for x in t})
        self.assertFalse(any(x["player_id"] in (1000, 1011) for x in result["appearances"]))
        self.assertEqual(len(result["exclusions"]), 2)

    def test_wyscout_missing_archive_is_not_accepted_as_zero_activity(self):
        m, _, p, t = wyscout_fixture()
        result = import_wyscout([m], {}, p, t, snapshot_id="snapshot:invented",
                                season_label="2017/18", period_start="2017-07-01", period_end="2018-06-30",
                                stage_policy=wyscout_stage_policy())
        self.assertEqual(result["periods"], [])
        self.assertEqual(result["coverage"]["missing_payload_matches"], [100])

    def test_wyscout_duration_does_not_establish_regular_competition_stage(self):
        m, e, p, t = wyscout_fixture()
        m.update(competitionId=444, label="Invented Cup Final")
        self.assertEqual(m["duration"], "Regular")
        options = dict(snapshot_id="snapshot:invented", season_label="2017/18",
                       period_start="2017-07-01", period_end="2018-06-30")
        with self.assertRaisesRegex(DataError, "stage_policy_required"):
            import_wyscout([m], {100: e}, p, t, **options)
        with self.assertRaisesRegex(DataError, "unreviewed_wyscout_regular_stage_scope"):
            import_wyscout([m], {100: e}, p, t, stage_policy=wyscout_stage_policy(), **options)
        with self.assertRaisesRegex(DataError, "unsupported_wyscout_stage_policy"):
            import_wyscout([m], {100: e}, p, t,
                           stage_policy=wyscout_stage_policy(444, stage="playoff"), **options)

    def test_wyscout_stage_scope_preserves_exact_source_season(self):
        m, e, p, t = wyscout_fixture()
        with self.assertRaisesRegex(DataError, "unreviewed_wyscout_regular_stage_scope"):
            import_wyscout([m], {100: e}, p, t, snapshot_id="snapshot:invented", season_label="2017/18",
                           period_start="2017-07-01", period_end="2018-06-30",
                           stage_policy=wyscout_stage_policy(season=78))

    def test_wyscout_stage_policy_rejects_duplicate_and_unverified_scopes(self):
        m, e, p, t = wyscout_fixture()
        options = dict(snapshot_id="snapshot:invented", season_label="2017/18",
                       period_start="2017-07-01", period_end="2018-06-30")
        for policy in ({"schema_version": True, "scopes": []},
                       wyscout_stage_policy(stage="unknown"), wyscout_stage_policy()):
            if policy.get("schema_version") is not True and policy["scopes"][0]["stage"] == "regular":
                policy["scopes"][0]["evidence"] = " "
            with self.subTest(policy=policy), self.assertRaises(DataError):
                import_wyscout([m], {100: e}, p, t, stage_policy=policy, **options)
        duplicate = wyscout_stage_policy()
        duplicate["scopes"].append(dict(duplicate["scopes"][0]))
        with self.assertRaisesRegex(DataError, "duplicate_wyscout_stage_policy_scope"):
            import_wyscout([m], {100: e}, p, t, stage_policy=duplicate, **options)

    def test_wyscout_missing_dismissal_status_is_not_zero(self):
        m, e, p, t = wyscout_fixture()
        del m["teamsData"]["10"]["formation"]["lineup"][0]["redCards"]
        result = wyscout_match(m, e, {x["wyId"]: x for x in p}, {x["wyId"]: x for x in t})
        self.assertFalse(any(x["player_id"] == 1000 for x in result["appearances"]))
        self.assertEqual(result["exclusions"][0]["reason"], "historical_wyscout_dismissal_status_unavailable")

    def test_source_spelling_variants_preserve_aliases_without_identity_merge(self):
        m, e, l = fixture()
        second = deepcopy(m)
        second.update(match_id=101, match_date="2015-09-20")
        other_lineups = deepcopy(l)
        other_lineups[0]["lineup"][0]["player_name"] = "Invented Alias"
        result = import_statsbomb([m, second], {100: e, 101: e}, {100: l, 101: other_lineups},
                                 snapshot_id="snapshot:invented", season_label="2015/16",
                                 period_start="2015-07-01", period_end="2016-06-30")
        row = result["periods"][0]
        self.assertEqual(row["appearances"], 2)
        self.assertEqual(row["context"]["source_player_labels"], ["Invented Alias", "Invented Player 1000"])

    def test_mixed_outfield_requires_explicit_policy_and_keeps_source_ids(self):
        m, e, l = fixture()
        other = deepcopy(m)
        other.update(match_id=101, match_date="2015-09-20")
        changed = deepcopy(l)
        changed[0]["lineup"][0]["positions"][0].update(position_id=2, position="Right Back")
        args = ([m, other], {100: e, 101: e}, {100: l, 101: changed})
        options = dict(snapshot_id="snapshot:invented", season_label="2015/16",
                       period_start="2015-07-01", period_end="2016-06-30")
        self.assertIsNone(import_statsbomb(*args, **options)["periods"][0]["position"])
        row = import_statsbomb(*args, **options, allow_mixed_outfield=True)["periods"][0]
        self.assertEqual(row["position"], MIXED_OUTFIELD)
        self.assertEqual(row["context"]["source_position_ids"], [2, 14])
        self.assertEqual(row["context"]["position_policy"], "known_outfield_mixed_explicit_v2")

    def test_excluded_goalkeeper_observation_cannot_create_clean_outfield_period(self):
        m, e, l = fixture()
        other = deepcopy(m)
        other.update(match_id=101, match_date="2015-09-20")
        changed = deepcopy(l)
        player = changed[0]["lineup"][0]
        player["positions"][0].update(position_id=1, position="Goalkeeper")
        player["cards"] = [{"card_type": "Red Card", "time": "70:00", "period": 2}]
        result = import_statsbomb([m, other], {100: e, 101: e}, {100: l, 101: changed},
                                  snapshot_id="snapshot:invented", season_label="2015/16",
                                  period_start="2015-07-01", period_end="2016-06-30", allow_mixed_outfield=True)
        row = result["periods"][0]
        self.assertEqual(row["appearances"], 1)
        self.assertIsNone(row["position"])
        self.assertEqual(row["context"]["source_position_ids"], [1, 14])

    def test_unknown_position_does_not_enter_mixed_outfield_category(self):
        m, e, l = fixture()
        l[0]["lineup"][0]["positions"][0].update(position_id=999, position="Unknown")
        result = import_statsbomb([m], {100: e}, {100: l}, snapshot_id="snapshot:invented",
                                  season_label="2015/16", period_start="2015-07-01", period_end="2016-06-30",
                                  allow_mixed_outfield=True)
        row = result["periods"][0]
        self.assertIsNone(row["position"])
        self.assertTrue(row["context"]["source_position_evidence"]["unknown"])

    def test_position_policy_refuses_truthy_string(self):
        m, e, l = fixture()
        with self.assertRaisesRegex(DataError, "boolean"):
            import_statsbomb([m], {100: e}, {100: l}, snapshot_id="snapshot:invented", season_label="2015/16",
                             period_start="2015-07-01", period_end="2016-06-30", allow_mixed_outfield="yes")

    def test_unrostered_actor_evidence_cannot_be_hidden_by_match_rejection(self):
        m, e, l = fixture()
        other = deepcopy(m)
        other.update(match_id=101, match_date="2015-09-20")
        changed = deepcopy(l)
        changed[0]["lineup"] = changed[0]["lineup"][1:]
        result = import_statsbomb([m, other], {100: e, 101: e}, {100: l, 101: changed},
                                  snapshot_id="snapshot:invented", season_label="2015/16",
                                  period_start="2015-07-01", period_end="2016-06-30", allow_mixed_outfield=True)
        row = result["periods"][0]
        self.assertEqual(row["appearances"], 1)
        self.assertIsNone(row["position"])
        self.assertTrue(row["context"]["source_position_evidence"]["unknown"])

    def test_exclusion_counts_remain_in_full_source_season_identity(self):
        m, e, l = fixture()
        other = deepcopy(m)
        other.update(match_id=101, match_date="2015-09-20")
        other["season"]["season_id"] = 28
        changed = deepcopy(l)
        changed[0]["lineup"][0]["cards"] = [{"card_type": "Red Card", "time": "70:00", "period": 2}]
        result = import_statsbomb([m, other], {100: e, 101: e}, {100: l, 101: changed},
                                  snapshot_id="snapshot:invented", season_label="Invented two-season subset",
                                  period_start="2015-07-01", period_end="2016-06-30")
        row = next(r for r in result["periods"] if r["identity"]["player_id"] == 1000)
        self.assertEqual(row["identity"]["season"], 27)
        self.assertEqual(row["coverage"]["excluded_appearances"], 0)
        self.assertEqual(result["exclusions"][0]["season"], 28)


if __name__ == "__main__":
    unittest.main()
