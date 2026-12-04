"""Main scouting flows over the pre-trained fictional bundle."""

import os
import hashlib
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from style_xi.demo import load_demo
from style_xi.artifacts import ArtifactStore, publish_candidate
from style_xi import workspace as ws
from style_xi.scout_ui import demo_bundle
from style_xi.periods import period_key, search_periods
from style_xi.storage import atomic_json, digest

APP = Path(__file__).resolve().parents[1] / "app.py"


class ScoutingInterfaceTests(unittest.TestCase):
    def app(self):
        with patch.dict(os.environ, {"STYLE_XI_TRUST_FILE": "", "STYLE_XI_TRUST_SHA256": ""}):
            app = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertEqual(len(app.exception), 0)
        return app

    def test_pretrained_offline_default_has_reference_and_matches(self):
        demo_bundle.clear()
        with patch("style_xi.model.train_model", side_effect=AssertionError("serving must not train")), \
             patch("socket.create_connection", side_effect=AssertionError("network forbidden")):
            app = self.app()
        self.assertEqual(app.title[0].value, "Find a match")
        self.assertTrue(any("Fictional players" in c.value for c in app.caption))
        self.assertTrue(app.button(key="sx_save_reference"))
        self.assertEqual(len([b for b in app.button if b.key.startswith("sx_save_")]), 13)

    def test_filter_empty_state_does_not_change_frozen_model(self):
        before = digest(load_demo()["model"])
        app = self.app()
        app.text_input(key="sx_candidate_search").set_value("nobody-at-all").run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any("No eligible candidates" in x.value for x in app.info))
        self.assertEqual(digest(load_demo()["model"]), before)
        app.multiselect(key="sx_target_seasons").set_value([]).run()
        self.assertTrue(any("No eligible candidates" in x.value for x in app.info))

    def test_initial_reference_prefers_supported_full_sample_but_keeps_explicit_short_choice(self):
        bundle = load_demo()
        full = next(p for p in search_periods(bundle["periods"]) if p["season_label"] == "2025/26")
        short = deepcopy(full)
        short.update(period_end="2025-08-31", minutes=90, appearances=1,
                     source_matches=full["source_matches"][:1])
        short["period_id"] = period_key(short["identity"], short["period_start"], short["period_end"], short["spell_id"])
        bundle["periods"].append(short)
        with patch("style_xi.scout_ui.demo_bundle", return_value=bundle):
            app = self.app()
            self.assertEqual(app.selectbox(key="sx_reference_id").value, full["period_id"])
            app.selectbox(key="sx_reference_id").set_value(short["period_id"]).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any("insufficient exposure" in warning.value for warning in app.warning))

    def test_save_note_clear_undo_and_session_isolation(self):
        app = self.app()
        app.button(key="sx_save_reference").click().run()
        self.assertTrue(app.button(key="sx_save_reference").disabled)
        app.radio(key="sx_page").set_value("Shortlists").run()
        self.assertEqual(len(app.exception), 0)
        note = '<script>alert("plain text")</script> Watch the next match.'
        app.text_area[0].set_value(note).run()
        saved = app.session_state["sx_workspace"]
        self.assertEqual(saved["lists"][0]["entries"][0]["note"], note)
        app.button(key="sx_clear_list").click().run()
        self.assertEqual(app.session_state["sx_workspace"]["lists"][0]["entries"], [])
        app.button(key="sx_undo_button").click().run()
        self.assertEqual(app.session_state["sx_workspace"]["lists"][0]["entries"][0]["note"], note)
        other = self.app()
        self.assertEqual(other.session_state["sx_workspace"]["lists"][0]["entries"], [])

    def test_named_lists_and_reference_changes_preserve_notes(self):
        app = self.app()
        app.radio(key="sx_page").set_value("Shortlists").run()
        next(x for x in app.text_input if x.label == "New shortlist name").set_value("Winter review")
        next(x for x in app.button if x.label == "Create shortlist").click().run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.selectbox(key="sx_list_picker").value, "Winter review")
        app.radio(key="sx_page").set_value("Find a match").run()
        app.button(key="sx_save_reference").click().run()
        ids = app.selectbox(key="sx_reference_id").options
        app.selectbox(key="sx_reference_id").select_index(1).run()
        self.assertEqual(len(app.exception), 0)
        lists = app.session_state["sx_workspace"]["lists"]
        self.assertEqual(len(next(x["entries"] for x in lists if x["name"] == "Winter review")), 1)

    def test_groups_and_two_period_comparison_use_shared_services(self):
        app = self.app()
        button = next(b for b in app.button if b.key.startswith("sx_compare_"))
        button.click().run()
        app.radio(key="sx_page").set_value("Compare").run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.multiselect(key="sx_comparison_picker").value), 2)
        self.assertTrue(any(e.label == "Comparison table" for e in app.expander))
        app.radio(key="sx_page").set_value("Style groups").run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(app.selectbox(key="sx_group"))
        self.assertTrue(any("measured pattern" in c.value for c in app.caption))

    def test_comparison_capacity_preserves_the_existing_selection(self):
        app = self.app()
        reference = app.selectbox(key="sx_reference_id").value
        others = [p["period_id"] for p in load_demo()["periods"] if p["period_id"] != reference][:3]
        current = [reference, *others]
        app.session_state["sx_comparison"] = current
        app.run()
        controls = [b for b in app.button if b.key.startswith("sx_compare_")]
        self.assertTrue(controls)
        self.assertTrue(all(b.disabled for b in controls))
        self.assertEqual(app.session_state["sx_comparison"], current)
        self.assertTrue(any("4 of 4" in c.value for c in app.caption))

    def test_reference_and_comparison_survive_navigation_and_report_preparation(self):
        app = self.app()
        reference = app.selectbox(key="sx_reference_id").value
        candidate = next(b for b in app.button if b.key.startswith("sx_compare_"))
        candidate_id = candidate.key.removeprefix("sx_compare_")
        app.button(key="sx_save_" + candidate_id).click().run()
        app.button(key="sx_compare_" + candidate_id).click().run()
        expected = [reference, candidate_id]
        app.radio(key="sx_page").set_value("Compare").run()
        self.assertEqual(app.multiselect(key="sx_comparison_picker").value, expected)
        app.radio(key="sx_page").set_value("Shortlists").run()
        self.assertEqual(app.session_state["sx_reference"], reference)
        self.assertEqual(app.session_state["sx_comparison"], expected)
        with patch("style_xi.scout_ui.ws.export_report", wraps=ws.export_report) as report:
            app.button(key="sx_prepare_downloads").click().run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(report.call_args.kwargs["context"]["reference_period_id"], reference)
        self.assertIn("Distance squared:", ws.export_report(*report.call_args.args, **report.call_args.kwargs))
        app.radio(key="sx_page").set_value("Find a match").run()
        self.assertEqual(app.selectbox(key="sx_reference_id").value, reference)
        self.assertEqual(app.session_state["sx_comparison"], expected)

    def test_untrusted_registration_falls_back_without_paths_or_errors(self):
        with patch.dict(os.environ, {"STYLE_XI_TRUST_FILE": "/unavailable/operator-secret-location",
                                     "STYLE_XI_TRUST_SHA256": "0" * 64}):
            app = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any("Approved local data is unavailable" in w.value for w in app.warning))
        self.assertFalse(any("operator-secret-location" in w.value for w in app.warning))

    def test_profiles_only_approval_cannot_compute_comparisons_or_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = load_demo()
            receipt = publish_candidate(bundle, root / "profiles")
            trust = {"schema_version": 1, "kind": "style_xi_operator_trust", "held_matches": [],
                     "artifacts": {"Profile review": {"directory": "profiles",
                         **{key: receipt[key] for key in ("sha256", "model_sha256", "periods_sha256")},
                         "capabilities": ["profiles"], "revoked": False, "decision": "fictional",
                         "evidence_sha256": "1" * 64}}}
            # Operator identifiers are slugs; display labels are independent.
            trust["artifacts"]["profile-review"] = trust["artifacts"].pop("Profile review")
            atomic_json(root / "trust.json", trust)
            ArtifactStore(root / "trust.json", hashlib.sha256((root / "trust.json").read_bytes()).hexdigest()).activate("profile-review")
            with patch.dict(os.environ, {"STYLE_XI_TRUST_FILE": str(root / "trust.json"),
                   "STYLE_XI_TRUST_SHA256": hashlib.sha256((root / "trust.json").read_bytes()).hexdigest()}), \
                 patch("style_xi.scout_ui.explain_pair", side_effect=AssertionError("distance forbidden")):
                app = AppTest.from_file(str(APP), default_timeout=30).run()
                app.selectbox(key="sx_dataset").set_value("profile-review").run()
                app.button(key="sx_save_reference").click().run()
                app.radio(key="sx_page").set_value("Compare").run()
                self.assertEqual(len(app.exception), 0)
                self.assertTrue(any("Comparison distances are unavailable" in i.value for i in app.info))
                app.radio(key="sx_page").set_value("Shortlists").run()
                self.assertEqual(len(app.exception), 0)
                self.assertFalse(any(b.key == "sx_prepare_downloads" for b in app.button))
                self.assertTrue(any("downloads are unavailable" in i.value for i in app.info))

    def test_imported_markdown_names_stay_plain_labels(self):
        app = self.app()
        period = load_demo()["periods"][0]
        entry = ws.make_entry(period, "fictional-style-lab-v1", load_demo()["model"]["model_id"])
        entry["player_name"] = "![track](https://tracking.invalid/image.png)"
        entry["team_name"] = "[Club](https://tracking.invalid/)"
        app.session_state["sx_workspace"] = ws.add_entry(ws.new_workspace(), "Shortlist", entry)
        app.radio(key="sx_page").set_value("Shortlists").run()
        self.assertEqual(len(app.exception), 0)
        self.assertIn(r"\!\[track\]", app.text_area[0].label)
        self.assertFalse(any("[Club](https://" in c.value for c in app.caption))


if __name__ == "__main__":
    unittest.main()
