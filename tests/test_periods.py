"""Period identity, explicit availability and source-profile adapter behavior."""

from copy import deepcopy
import unittest

from style_xi.features import profile_period, registry
from style_xi.periods import (available_seasons, index_periods, make_period, normalized_search,
                              search_periods, validate_period)
from style_xi.storage import DataError


def period(pid=1001, vector=(0, 0, 0, 0), **kwargs):
    identity = {"provider": "highlightly", "competition_id": 101, "season": 2025,
                "stage": "regular", "team_id": 201, "player_id": pid}
    identity.update(kwargs.pop("identity", {}))
    values = {s["key"]: v for s, v in zip(registry(), vector)}
    values.update(kwargs.pop("features", {}))
    settings = {"period_start": "2025-08-01", "period_end": "2026-05-31", "player_name": f"Invented {pid}",
                "team_name": "Fictional Athletic", "competition_name": "Fictional League",
                "season_label": "2025/26", "position": "Midfielder", "minutes": 270,
                "appearances": 3, "feature_contract": "highlightly-activity-v2", "features": values,
                "source_matches": [1, 2, 3], "source_snapshot_ids": ["fictional_snapshot"]}
    settings.update(kwargs)
    return make_period(identity, **settings)


class PeriodTests(unittest.TestCase):
    def test_feature_contracts_keep_recorded_and_elapsed_exposure_distinct(self):
        recent = registry()
        events = registry("statsbomb-events-v1")
        self.assertTrue(all(s["denominator"] == "recorded_minutes" for s in recent))
        rates = [s for s in events if s["key"].endswith("_per_90")]
        self.assertEqual(len(rates), 7)
        self.assertTrue(all(s["denominator"] == "elapsed_minutes" for s in rates))
        self.assertTrue(all(s["unit"] == "actions_per_90_elapsed_minutes" for s in rates))
        self.assertEqual(next(s for s in events if s["key"] == "forward_pass_share")["unit"], "fraction")

    def test_identity_keeps_period_spell_stage_and_team_separate(self):
        original = period()
        relabelled = period(player_name="Changed display label")
        self.assertEqual(original["period_id"], relabelled["period_id"])
        changes = [period(spell_id="return"), period(identity={"team_id": 202}),
                   period(identity={"stage": "playoff"}), period(period_end="2026-01-01")]
        self.assertEqual(len({p["period_id"] for p in [original, *changes]}), 5)
        for changed in changes:
            self.assertEqual(changed["person_id"], original["person_id"])

    def test_accents_club_tokens_and_year_offer_explicit_choices(self):
        first = period(player_name="Émile Vélas", team_name="Porto Coração")
        second = period(1002, identity={"season": 2026}, season_label="2026/27",
                        period_start="2026-08-01", period_end="2027-05-31")
        self.assertEqual(search_periods([first, second], "emile coracao"), [first])
        seasons = available_seasons([first, second], 2026)
        self.assertEqual([s["season_label"] for s in seasons], ["2025/26", "2026/27"])
        self.assertEqual(search_periods([first, second], seasons=[2026]), [second])

    def test_non_decomposing_latin_search_aliases_casefold(self):
        for label, alias in (("Ødegaard", "odegaard"), ("ŁUKASZ", "lukasz"),
                             ("Ægir", "aegir"), ("ŒLUND", "oelund"),
                             ("ĐORĐE", "dorde"), ("Þór", "thor"), ("ÐÁÐI", "dadi")):
            with self.subTest(label=label):
                self.assertEqual(normalized_search(label), alias)
        self.assertEqual(normalized_search("  東京  Øster "), "東京 oster")

    def test_search_aliases_preserve_display_labels_and_distinct_identities(self):
        first = period(player_name="Invented Øster", team_name="Ægir Œrn")
        second = period(1002, player_name="Invented Oster", team_name="Ægir Œrn")
        rows = [first, second]
        before = deepcopy(rows)
        found = search_periods(rows, "oster aegir oern")
        self.assertEqual({p["period_id"] for p in found}, {first["period_id"], second["period_id"]})
        self.assertEqual(rows, before)
        self.assertEqual(first["player_name"], "Invented Øster")
        self.assertEqual(first["team_name"], "Ægir Œrn")
        self.assertNotEqual(first["identity"], second["identity"])

    def test_missing_and_genuine_zero_are_distinct(self):
        missing = period(features={"passes_per_90": None})
        zero = period()
        self.assertIsNone(missing["features"]["passes_per_90"])
        self.assertEqual(zero["features"]["passes_per_90"], 0)

    def test_duplicate_matches_and_malformed_values_fail(self):
        for settings in ({"source_matches": [1, 1, 2]}, {"minutes": True}, {"appearances": 2},
                         {"features": {"passes_per_90": float("nan")}},
                         {"features": {"dribbles_per_90": -1}}, {"player_name": "bad\x00label"},
                         {"period_end": "2024-01-01"}):
            with self.subTest(settings=settings), self.assertRaises(DataError):
                period(**settings)
        bad = period()
        bad["identity"]["player_id"] += 1
        with self.assertRaisesRegex(DataError, "digest"):
            validate_period(bad)
        for key, value in (("feature_contract", []), ("identity", None), ("source_matches", {})):
            bad = period()
            bad[key] = value
            with self.assertRaises(DataError):
                validate_period(bad)

    def test_duplicate_period_ids_do_not_silently_overwrite(self):
        with self.assertRaisesRegex(DataError, "duplicate"):
            index_periods([period(), period()])

    def test_profile_adapter_keeps_metric_completeness_and_original_context(self):
        row = period()
        metrics = {key: {"value": val, "reason": None, "coverage": {"inputs_complete": True}}
                   for key, val in row["features"].items()}
        metrics["passes_per_90"]["coverage"]["inputs_complete"] = False
        profile = {**row["identity"], "accepted_minutes": 270, "accepted_appearances": 3,
                   "contributing_match_ids": [1, 2, 3], "metrics": metrics,
                   "display_names": {"player": ["Invented"], "team": ["Fictional"], "competition": ["League"]}}
        made = profile_period(profile, period_start="2025-08-01", period_end="2026-05-31", position="Midfielder")
        self.assertIsNone(made["features"]["passes_per_90"])
        self.assertEqual(made["context"]["metrics"], metrics)
        made["context"]["metrics"]["passes_per_90"]["value"] = 999
        self.assertEqual(profile["metrics"]["passes_per_90"]["value"], 0)
        self.assertEqual(row["features"]["passes_per_90"], 0)


if __name__ == "__main__":
    unittest.main()
