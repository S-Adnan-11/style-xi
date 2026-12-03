"""Independent numerical expectations and fictional trained-model workflows."""

from copy import deepcopy
import json
import math
import unittest

from style_xi.features import registry
from style_xi.model import (cluster_groups, explain_pair, predict_cluster, project_period,
                            retrieve, train_model, transform, validate_model)
from style_xi.storage import DataError, digest
from test_periods import period


def numerical_rows():
    return [period(pid, vector) for pid, vector in
            zip((1001, 1002, 1003), ((0, 0, 0, 0), (1, 2, 0, 0), (2, 4, 0, 0)))]


def clustered_rows():
    rows = []
    for i in range(60):
        base = 10 if i < 30 else 100
        rows.append(period(2000 + i, (base + i % 5, base / 2 + i % 3,
                                      base / 3 + i % 7, base / 4 + i % 4)))
    return rows


class ModelNumericalTests(unittest.TestCase):
    def setUp(self):
        self.rows = numerical_rows()
        self.model = train_model(self.rows, training_ids=[p["period_id"] for p in self.rows])

    def test_literal_training_scales_and_contribution_arithmetic(self):
        self.assertEqual(self.model["center"], [1, 2, 0, 0])
        self.assertAlmostEqual(self.model["scale"][0], math.sqrt(2 / 3))
        self.assertAlmostEqual(self.model["scale"][1], math.sqrt(8 / 3))
        self.assertEqual(self.model["weights"], [0.5, 0.5, 0, 0])
        pair = explain_pair(self.model, self.rows[0], self.rows[1])
        self.assertAlmostEqual(pair["distance_squared"], 1.5)
        self.assertAlmostEqual(pair["distance"], math.sqrt(1.5))
        self.assertAlmostEqual(sum(f["squared_distance_contribution"] for f in pair["features"]), 1.5)
        self.assertEqual(pair["features"][2]["weight"], 0)
        self.assertIsNone(pair["features"][2]["standardized_delta"])

    def test_training_only_no_outlier_leakage_and_canonical_order(self):
        outlier = period(1004, (10000, 20000, 0, 0), identity={"season": 2026})
        all_rows = self.rows + [outlier]
        model = train_model(all_rows, training_ids=[p["period_id"] for p in self.rows])
        self.assertEqual(model["center"], self.model["center"])
        self.assertEqual(model["scale"], self.model["scale"])
        self.assertEqual(model["training"]["periods_sha256"], self.model["training"]["periods_sha256"])
        self.assertEqual(len(model["inference_scopes"]), 2)
        other = train_model(list(reversed(all_rows)), training_ids=[p["period_id"] for p in reversed(self.rows)])
        self.assertEqual(model, other)

    def test_fixed_filters_full_precision_ties_and_before_limit(self):
        before = digest(self.model)
        result = retrieve(self.model, self.rows, self.rows[1]["period_id"])
        self.assertEqual([p["rank"] for p in result["matches"]], [1, 1])
        self.assertEqual([p["tie_size"] for p in result["matches"]], [2, 2])
        wanted = self.rows[2]["period_id"]
        selected = retrieve(self.model, self.rows, self.rows[1]["period_id"], filters={"period_ids": [wanted]}, limit=1)
        self.assertEqual(selected["matches"][0]["candidate_id"], wanted)
        self.assertEqual(selected["filtered_count"], 1)
        self.assertEqual(digest(self.model), before)

    def test_same_person_other_spell_and_crosswalk_are_excluded(self):
        other_spell = period(1001, (1, 2, 0, 0), spell_id="other")
        verified_alias = period(4000, (1, 2, 0, 0), person_id=self.rows[0]["person_id"],
                                context={"crosswalk_evidence": "fictional_verified_identity"})
        result = retrieve(self.model, self.rows + [other_spell, verified_alias], self.rows[0]["period_id"])
        rejected = {x["period_id"]: x["reasons"] for x in result["excluded"]}
        self.assertIn("same_person", rejected[other_spell["period_id"]])
        self.assertIn("same_person", rejected[verified_alias["period_id"]])
        self.assertEqual(result["eligible_count"], 2)

    def test_missing_inactive_feature_unknown_scope_and_goalkeeper_unavailable(self):
        missing = period(4001, (1, 2, 0, 0), features={"duels_per_90": None})
        goalkeeper = period(4002, (1, 2, 0, 0), position="Goalkeeper")
        unsupported = period(4003, (1, 2, 0, 0), identity={"competition_id": 999})
        result = retrieve(self.model, self.rows + [missing, goalkeeper, unsupported], self.rows[0]["period_id"])
        reasons = {x["period_id"]: x["reasons"] for x in result["excluded"]}
        self.assertIn("missing_feature:duels_per_90", reasons[missing["period_id"]])
        self.assertIn("unsupported_observed_position", reasons[goalkeeper["period_id"]])
        self.assertIn("incompatible_model_scope", reasons[unsupported["period_id"]])
        self.assertEqual(retrieve(self.model, [missing], missing["period_id"])["matches"], [])

    def test_verified_age_filter_refuses_unknown_metadata(self):
        unverified = deepcopy(self.rows[1])
        unverified["context"] = {"age": 21}
        verified = deepcopy(self.rows[2])
        verified["context"] = {"age": 22, "age_verified": True}
        result = retrieve(self.model, [self.rows[0], unverified, verified], self.rows[0]["period_id"],
                          filters={"max_age": 23})
        self.assertEqual([p["candidate_id"] for p in result["matches"]], [verified["period_id"]])

    def test_numeric_roundtrip_digest_and_unknown_versions_fail_closed(self):
        frozen = json.loads(json.dumps(self.model, allow_nan=False))
        self.assertEqual(validate_model(frozen), self.model)
        self.assertEqual(transform(frozen, self.rows[0]), transform(self.model, self.rows[0]))
        for key, value in (("schema_version", True), ("kind", "pickle"), ("scale", [1]),
                           ("center", [float("nan"), 2, 0, 0]), ("model_id", "0" * 64),
                           ("feature_order", [[], "passes_per_90"]), ("training", {})):
            altered = deepcopy(self.model)
            altered[key] = value
            with self.subTest(key=key), self.assertRaises(DataError):
                validate_model(altered)

    def test_robust_scaling_literal_iqr_and_no_group_fabrication(self):
        model = train_model(self.rows, training_ids=[p["period_id"] for p in self.rows], scaling="robust")
        self.assertEqual(model["center"], [1, 2, 0, 0])
        self.assertEqual(model["scale"], [1, 2, 1, 1])
        self.assertFalse(model["clusters"]["available"])
        self.assertIsNone(predict_cluster(model, self.rows[0]))
        self.assertFalse(cluster_groups(model, self.rows)["available"])
        self.assertTrue(all(math.isfinite(v) for v in project_period(model, self.rows[0])))

    def test_family_balance_is_independent_of_dimension_count(self):
        specs = registry("statsbomb-events-v1")
        rows = [period(5000 + i, feature_contract="statsbomb-events-v1",
                       features={s["key"]: i / 2 if s["unit"] == "fraction" else i * (j + 1)
                                 for j, s in enumerate(specs)}) for i in range(3)]
        model = train_model(rows, training_ids=[p["period_id"] for p in rows])
        self.assertAlmostEqual(model["weights"][0], 1 / 14)
        self.assertAlmostEqual(model["weights"][1], 1 / 14)
        self.assertAlmostEqual(sum(model["weights"]), 1)
        self.assertAlmostEqual(model["weights"][2], 1 / 7)

    def test_invalid_training_and_request_settings_fail(self):
        keys = [p["period_id"] for p in self.rows]
        for settings in ({"training_ids": keys + keys}, {"training_ids": keys[:2]},
                         {"training_ids": keys, "k_values": [0]},
                         {"training_ids": keys, "min_stability": float("inf")},
                         {"training_ids": keys, "feature_keys": ["shots_per_90"]}):
            with self.subTest(settings=settings), self.assertRaises(DataError):
                train_model(self.rows, **settings)
        for settings in ({"limit": True}, {"limit": 0}, {"filters": {"unknown": True}},
                         {"filters": {"min_minutes": float("nan")}}):
            with self.subTest(settings=settings), self.assertRaises(DataError):
                retrieve(self.model, self.rows, keys[0], **settings)

    def test_overlapping_training_exposure_is_rejected(self):
        overlapping = period(1001, (2, 4, 0, 0), spell_id="overlap")
        rows = self.rows + [overlapping]
        with self.assertRaisesRegex(DataError, "repeat_person_match"):
            train_model(rows, training_ids=[p["period_id"] for p in rows])

    def test_explicit_mixed_outfield_policy_does_not_widen_defaults(self):
        mixed = deepcopy(self.rows)
        for row in mixed:
            row["position"] = "Outfield (mixed observations)"
        ids = [row["period_id"] for row in mixed]
        with self.assertRaisesRegex(DataError, "ineligible"):
            train_model(mixed, training_ids=ids)
        model = train_model(mixed, training_ids=ids,
                            eligible_positions=["Outfield (mixed observations)"])
        self.assertEqual(model["eligibility"]["positions"], ["Outfield (mixed observations)"])
        self.assertEqual(len(retrieve(model, mixed, ids[0])["matches"]), 2)
        self.assertEqual(self.model["eligibility"]["positions"], ["Defender", "Midfielder", "Forward"])
        with self.assertRaisesRegex(DataError, "position_policy"):
            train_model(mixed, training_ids=ids, eligible_positions=["Goalkeeper"])


class ClusterTests(unittest.TestCase):
    def test_reproducible_groups_stability_and_independent_nearest_center(self):
        rows = clustered_rows()
        ids = [p["period_id"] for p in rows]
        model = train_model(rows, training_ids=ids, k_values=(2, 3), min_stability=0.6)
        groups = cluster_groups(model, rows)
        self.assertTrue(groups["available"])
        self.assertEqual(model["clusters"]["k"], 2)
        self.assertEqual(sorted(g["size"] for g in groups["groups"]), [30, 30])
        diagnostic = next(d for d in model["clusters"]["diagnostics"] if d["k"] == 2)
        self.assertGreaterEqual(min(diagnostic["seed_ari"] + diagnostic["resample_ari"]), 0.6)
        self.assertEqual(model, train_model(list(reversed(rows)), training_ids=list(reversed(ids)), k_values=(2, 3)))
        vector = transform(model, rows[0])
        squared = [sum((a - b) ** 2 for a, b in zip(vector, center)) for center in model["clusters"]["centers"]]
        self.assertEqual(predict_cluster(model, rows[0]), squared.index(min(squared)))
        unrestricted = retrieve(model, rows, ids[0], limit=100)
        self.assertEqual(len(unrestricted["matches"]), 59)
        self.assertEqual(len({predict_cluster(model, rows[next(i for i, p in enumerate(rows) if p['period_id'] == n['candidate_id'])])
                              for n in unrestricted["matches"]}), 2)
        selected = retrieve(model, rows, ids[0], filters={"cluster": predict_cluster(model, rows[0])}, limit=100)
        self.assertEqual(len(selected["matches"]), 29)


if __name__ == "__main__":
    unittest.main()
