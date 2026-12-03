from copy import deepcopy
import json
import math
import re
import unittest

from style_xi.storage import DataError, digest
from style_xi import workspace as ws


def period(player=1, **changes):
    value = {"identity": {"provider": "invented", "competition_id": 1, "season": 2025,
                          "stage": "regular", "team_id": 10, "player_id": player},
             "period_start": "2025-08-01", "period_end": "2026-05-31", "spell_id": "season",
             "person_id": f"invented:{player}", "player_name": "Míra Reed", "team_name": "Vale FC",
             "season_label": "2025/26", "minutes": 900, "appearances": 10}
    value.update(changes)
    value["period_id"] = digest({key: value[key] for key in ("identity", "period_start", "period_end", "spell_id")})
    return value


def populated(note="Observe this player"):
    return ws.add_entry(ws.new_workspace(), "Shortlist", ws.make_entry(period(), "demo", "model-1", note))


class WorkspaceTests(unittest.TestCase):
    def test_roundtrip_names_notes_and_exact_period_identity(self):
        value = populated("First\nSecond line\tobserved")
        value = ws.create_list(value, "Later review")
        restored = ws.import_workspace(ws.new_workspace(), ws.export_workspace(value))
        self.assertEqual(value, restored)
        self.assertIsNot(value, restored)
        self.assertEqual(restored["lists"][0]["entries"][0]["identity"], period()["identity"])

    def test_duplicates_preserve_existing_note_and_session_values_are_detached(self):
        first = populated("Keep this")
        second = ws.add_entry(first, "Shortlist", ws.make_entry(period(), "new-data", "new-model", "Overwrite"))
        self.assertEqual(first, second)
        edited = ws.update_note(second, "Shortlist", period()["period_id"], "Edited")
        self.assertEqual(first["lists"][0]["entries"][0]["note"], "Keep this")
        self.assertEqual(edited["lists"][0]["entries"][0]["note"], "Edited")
        self.assertEqual(ws.new_workspace()["lists"][0]["entries"], [])

    def test_same_person_other_spell_retains_separate_notes(self):
        value = populated("First spell")
        other = period(spell_id="return", period_start="2026-01-01")
        value = ws.add_entry(value, "Shortlist", ws.make_entry(other, "demo", "model-1", "Return spell"))
        self.assertEqual(len(value["lists"][0]["entries"]), 2)
        self.assertNotEqual(value["lists"][0]["entries"][0]["period_id"], other["period_id"])

    def test_provider_season_id_is_not_guessed_as_calendar_year(self):
        historical = period(identity={"provider": "statsbomb", "competition_id": 7,
                            "season": 27, "stage": "regular", "team_id": 131, "player_id": 3672},
                            person_id="statsbomb:3672", season_label="2015/16",
                            period_start="2015-08-01", period_end="2016-05-31")
        value = ws.add_entry(ws.new_workspace(), "Shortlist", ws.make_entry(historical, "history", "model-1"))
        self.assertEqual(ws.parse_workspace(ws.export_workspace(value)), value)
        self.assertEqual(value["lists"][0]["entries"][0]["identity"]["season"], 27)

    def test_remove_clear_and_stale_undo(self):
        original = populated()
        removed, token = ws.remove_entry(original, "Shortlist", period()["period_id"])
        self.assertEqual(ws.restore(removed, token), original)
        cleared, token = ws.clear_list(original, "Shortlist")
        self.assertEqual(ws.restore(cleared, token), original)
        with self.assertRaisesRegex(DataError, "undo_is_stale"):
            ws.restore(ws.create_list(cleared, "Another"), token)

    def test_preview_keeps_stale_entries_notes_and_saved_model_context(self):
        value = populated("A retained note")
        preview = ws.preview_import(ws.export_workspace(value), [])
        self.assertEqual(preview["entry_count"], 1)
        self.assertEqual(preview["stale_entries"][0]["period_id"], period()["period_id"])
        self.assertEqual(preview["workspace"], value)
        self.assertFalse(ws.preview_import(ws.export_workspace(value), [period()["period_id"]])["stale_entries"])

    def test_malformed_import_never_changes_existing_state(self):
        original = populated()
        before = deepcopy(original)
        for raw in (b'{"kind":', b'\xff', b'[' * 5000 + b']' * 5000,
                    b'{"schema_version":1,"schema_version":2}',
                    b'{"number":NaN}', b'{"number":Infinity}', b'{"number":1e9999}',
                    b' ' * (ws.MAX_BYTES + 1)):
            with self.subTest(raw=raw[:30]), self.assertRaises(DataError):
                ws.import_workspace(original, raw)
            self.assertEqual(original, before)

    def test_unknown_approval_fields_and_identity_tampering_are_rejected(self):
        for mutation in (
                lambda value: value.update(approved=True),
                lambda value: value.update(schema_version=True),
                lambda value: value["lists"][0]["entries"][0].update(distance=0),
                lambda value: value["lists"][0]["entries"][0]["identity"].update(player_id=99),
                lambda value: value["lists"][0]["entries"][0].update(period_end="2026-02-31"),
                lambda value: value["lists"][0]["entries"][0].update(note="bad\u202etext"),
                lambda value: value["lists"][0]["entries"][0].update(note="bad\ud800text")):
            value = populated()
            mutation(value)
            with self.assertRaises(DataError):
                ws.parse_workspace(json.dumps(value).encode())

    def test_limits_and_casefolded_duplicate_lists(self):
        for name in ("", " ", "x" * 81, "End\x00", " padded "):
            with self.subTest(name=name), self.assertRaises(DataError):
                ws.new_workspace(name)
        with self.assertRaisesRegex(DataError, "duplicate_list_name"):
            ws.create_list(ws.new_workspace("Café"), "CAFE\u0301")
        with self.assertRaises(DataError):
            populated("x" * 2001)
        value = ws.new_workspace()
        value["lists"][0]["entries"] = [ws.make_entry(period(player=i + 1), "demo", "v1") for i in range(251)]
        with self.assertRaisesRegex(DataError, "entry_limit"):
            ws.validate_workspace(value)

    def test_report_escapes_notes_labels_and_preserves_stale_context(self):
        value = populated("# heading\n<script>unsafe</script>\n![track](https://bad.test/a)\n| table |")
        report = ws.export_report(value, context={"dataset_label": "Fictional", "model_id": "fixed-1",
                                                "source_credit": "Invented players", "limitations": ["Partial sample"]})
        self.assertIn("Statistical style similarity is not player ability", report)
        self.assertIn("This saved period is unavailable", report)
        self.assertIn("Saved dataset: demo; saved model: model\\-1", report)
        self.assertIn("> \\# heading", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("![track](", report)
        self.assertIn("2025-08-01 to 2026-05-31", report)
        live = ws.export_report(value, periods=[period()])
        self.assertIn("900 recorded minutes; 10 appearances", live)
        self.assertNotIn("Distance:", live)

    def test_report_recomputes_full_precision_contributions_and_keeps_context_separate(self):
        from style_xi.model import train_model
        from test_periods import period as model_period
        rows = [model_period(pid, vector) for pid, vector in
                zip((1001, 1002, 1003), ((0, 0, 0, 0), (1, 2, 0, 0), (2, 4, 0, 0)))]
        rows[1]["context"] = {"source_counts": {"passesSuccessful": 93, "passesTotal": 100},
                              "metrics": {"passes_success_pct": {
                                  "value": 93, "reason": None, "unit": "percent",
                                  "coverage": {"inputs_complete": True, "observed_appearances": 3,
                                               "observed_minutes": 270}}}}
        model = train_model(rows, training_ids=[p["period_id"] for p in rows])
        value = ws.add_entry(ws.new_workspace(), "Shortlist",
                             ws.make_entry(rows[1], "fictional", model["model_id"], "![image](https://bad.test)"))
        report = ws.export_report(value, periods=rows, model=model,
                                  context={"reference_period_id": rows[0]["period_id"]})
        squared = float(re.search(r"Distance squared: ([0-9.e+-]+)", report).group(1))
        self.assertAlmostEqual(squared, 1.5)
        self.assertAlmostEqual(float(re.search(r"Distance: ([0-9.e+-]+)", report).group(1)), math.sqrt(1.5))
        table = report.split("| Feature | Raw difference | Training scale | Weight | Squared contribution |\n", 1)[1]
        table = table.split("\n\n", 1)[0]
        contributions = [float(line.split("|")[-2].strip()) for line in table.splitlines()[1:] if line.startswith("|")]
        self.assertAlmostEqual(math.fsum(contributions), squared)
        self.assertIn(model["model_id"], report)
        self.assertIn("actions\\_per\\_90\\_recorded\\_minutes", report)
        self.assertIn("Context outside style distance", report)
        self.assertIn("| 93 | 100 |", report)
        self.assertNotIn("![image](", report)

    def test_report_missing_reference_incompatible_model_and_same_person_never_emit_stale_distance(self):
        from style_xi.model import train_model
        from test_periods import period as model_period
        rows = [model_period(pid, vector) for pid, vector in
                zip((1001, 1002, 1003), ((0, 0, 0, 0), (1, 2, 0, 0), (2, 4, 0, 0)))]
        model = train_model(rows, training_ids=[p["period_id"] for p in rows])
        original = ws.add_entry(ws.new_workspace(), "Shortlist", ws.make_entry(rows[1], "fictional", "old-model", "Keep note"))
        report = ws.export_report(original, periods=rows, model=model)
        self.assertIn("reference period is unavailable", report)
        self.assertNotIn("Distance squared:", report)
        self.assertIn("> Keep note", report)
        incompatible = model_period(1004, (1, 2, 0, 0), identity={"season": 2026})
        value = ws.add_entry(ws.new_workspace(), "Shortlist", ws.make_entry(incompatible, "fictional", "old-model"))
        report = ws.export_report(value, periods=rows + [incompatible], model=model,
                                  context={"reference_period_id": rows[0]["period_id"]})
        self.assertIn("incompatible\\_model\\_scope", report)
        self.assertNotIn("Distance squared:", report)
        report = ws.export_report(original, periods=rows, model=model,
                                  context={"reference_period_id": rows[1]["period_id"]})
        self.assertIn("this is the current reference period", report)
        self.assertNotIn("Distance squared:", report)
        with self.assertRaisesRegex(DataError, "model_context_mismatch"):
            ws.export_report(original, periods=rows, model=model, context={"model_id": "old-model"})


if __name__ == "__main__":
    unittest.main()
