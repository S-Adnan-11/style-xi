"""Recovered snapshot campaigns use the collector's existing fictional fixture."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_campaign
from style_xi.campaign import Campaign, VALIDATION_FAILURE
from style_xi.evaluation_snapshot import capture_evaluation_snapshot, read_evaluation_snapshot
from style_xi.pipeline import prepare_snapshot
from style_xi.storage import DataError, atomic_json, digest, read_json


class SnapshotDispositionTests(unittest.TestCase):
    def setUp(self):
        self.case = test_campaign.CampaignTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.quarantine_one()
        result = self.case.reviewed(self.case.transport).run(test_campaign.TOKEN, max_new_attempts=1)
        self.assertIsNone(result["collection_blocker"])
        self.assertFalse(result["workflow_halted"])
        self.root, self.mid = self.case.root, self.case.mid
        self.protocol = self.root / "protocol.md"
        self.protocol.write_text("Fictional recovered snapshot protocol.\n", encoding="utf-8")
        self.holds = self.root / "holds.json"
        atomic_json(self.holds, {"version": 1, "cases": {str(mid): {
            "match_id": mid, "hold_scope": "match", "analytical_use_allowed": False}
            for mid in (self.mid, self.mid + 1)}})
        self.output = self.root / "snapshots/recovered"

    def capture(self, **kwargs):
        options = {"protocol": self.protocol, "match_holds": self.holds,
                   "collection_disposition": self.case.decision_path}
        options.update(kwargs)
        return capture_evaluation_snapshot(self.case.make(), self.output, **options)

    def frozen(self, label):
        entry = read_json(self.output / "snapshot.json")["files"][label]
        return self.output / entry["path"]

    def reseal(self, changes):
        """Refresh file/index hashes so tests reach semantic checks without old pins."""
        descriptor = read_json(self.output / "snapshot.json")
        for label, document in changes.items():
            atomic_json(self.frozen(label), document)
        for entry in descriptor["files"].values():
            entry["sha256"] = hashlib.sha256((self.output / entry["path"]).read_bytes()).hexdigest()
        descriptor["input_manifest_sha256"] = digest(read_json(self.frozen("input_manifest")))
        atomic_json(self.output / "snapshot.json", descriptor)
        atomic_json(self.output / "READY.json", {"version": 1,
            "snapshot_sha256": hashlib.sha256((self.output / "snapshot.json").read_bytes()).hexdigest(),
            "input_manifest_sha256": descriptor["input_manifest_sha256"]})

    def test_exact_disposition_controls_and_whole_fixture_exclusion_are_frozen(self):
        path = self.case.decision_path
        path.write_text(json.dumps(self.case.decision, indent=3) + "\n", encoding="utf-8")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        calls = len(self.case.calls)
        receipt = self.capture()
        loaded = read_evaluation_snapshot(self.output, expected_snapshot_sha256=receipt["snapshot_sha256"],
            expected_input_manifest_sha256=receipt["input_manifest_sha256"])
        self.assertEqual(len(self.case.calls), calls)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(self.frozen("collection_disposition").read_bytes(), before[path])
        self.assertEqual(loaded["quarantine_failure"], self.case.failure)
        self.assertEqual(loaded["checkpoint"]["halted"], VALIDATION_FAILURE)
        self.assertEqual(loaded["import_result"], self.case.reviewed().inspect()[1])
        excluded = [r for r in loaded["import_result"]["excluded_records"] if r["match_id"] == self.mid]
        self.assertTrue(any(r["reasons"] == ["fixture_quarantined"] for r in excluded))
        self.assertNotIn(self.mid, {r["match_id"] for r in loaded["import_result"]["player_matches"]})
        self.assertEqual(loaded["holds"], read_json(self.holds))
        self.assertEqual(receipt["campaign_attempts"], 7)

    def test_campaign_supplied_disposition_is_also_supported(self):
        receipt = capture_evaluation_snapshot(self.case.reviewed(), self.output,
            protocol=self.protocol, match_holds=self.holds)
        self.assertEqual(receipt["campaign_attempts"], 7)

    def test_cli_capture_and_frozen_replay_after_live_advancement_and_removal(self):
        script = Path(__file__).resolve().parents[1] / "scripts/evaluation_snapshot.py"
        command = [sys.executable, "-B", str(script), "capture", "--campaign", str(self.case.path),
                   "--protocol", str(self.protocol), "--match-holds", str(self.holds),
                   "--collection-disposition", str(self.case.decision_path), "--output", str(self.output)]
        process = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        receipt = json.loads(process.stdout)
        original = read_evaluation_snapshot(self.output)
        self.case.reviewed(self.case.transport).run(test_campaign.TOKEN, max_new_attempts=1)
        self.assertEqual(len(self.case.campaign.client.ledger()["attempts"]), 8)
        self.assertEqual(read_evaluation_snapshot(self.output), original)
        self.case.campaign.root.rename(self.root / "unavailable-state")
        for path in (self.case.path, self.case.account, self.case.decision_path, self.protocol, self.holds):
            path.unlink()
        moved = self.root / "moved-bundle"
        self.output.rename(moved)
        process = subprocess.run([sys.executable, "-B", str(script), "verify", str(moved),
            "--expected-sha256", receipt["snapshot_sha256"],
            "--expected-input-manifest-sha256", receipt["input_manifest_sha256"]],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(json.loads(process.stdout), original["verification"])

    def test_missing_or_unreadable_disposition_cannot_publish(self):
        with self.assertRaises(DataError):
            self.capture(collection_disposition=None)
        self.case.decision_path.unlink()
        with self.assertRaisesRegex(DataError, "disposition_unreadable"):
            self.capture()
        self.assertFalse(self.output.exists())

    def test_every_disposition_binding_uses_the_collector_validator(self):
        changes = [("manifest_sha256", "0" * 64), ("version", True), ("reason", " "),
                   ("disposition", "release_for_analysis"), ("analytical_use_allowed", True)]
        for key, value in self.case.failure.items():
            changes.append(("failure", {**self.case.failure,
                key: value + 1 if type(value) is int else "changed"}))
        for key, value in changes:
            with self.subTest(key=key, value=value):
                atomic_json(self.case.decision_path, {**self.case.decision, key: value})
                with self.assertRaisesRegex(DataError, "disposition_mismatch"):
                    self.capture()
                self.assertFalse(self.output.exists())

    def test_disposition_requires_a_whole_match_analytical_hold(self):
        original = read_json(self.holds)
        for case in (None, {"match_id": self.mid, "hold_scope": "match", "analytical_use_allowed": True},
                     {"match_id": self.mid, "provider": "another", "hold_scope": "match", "analytical_use_allowed": False}):
            registry = deepcopy(original)
            if case is None:
                del registry["cases"][str(self.mid)]
            else:
                registry["cases"][str(self.mid)] = case
            atomic_json(self.holds, registry)
            with self.assertRaisesRegex(DataError, "hold_missing"):
                self.capture()
        self.assertFalse(self.output.exists())

    def test_additional_invalid_fixture_cannot_use_the_first_disposition(self):
        def invalid(*args):
            status, headers, raw = self.case.transport(*args)
            value = json.loads(raw)
            del value[0]["players"][0]["statistics"]["interceptionsTotal"]
            return status, headers, json.dumps(value).encode()
        result = self.case.reviewed(invalid).run(test_campaign.TOKEN, max_new_attempts=1)
        self.assertEqual(len(result["quarantined_fixtures"]), 2)
        with self.assertRaises(DataError):
            self.capture()
        self.assertFalse(self.output.exists())

    def test_unrelated_halts_in_each_control_remain_blocking(self):
        for path in (self.case.account, self.case.campaign.root / "requests.json",
                     self.case.campaign.root / "checkpoint.json"):
            raw = path.read_bytes()
            for halt in ("http_429", "cache_integrity_failure", VALIDATION_FAILURE):
                if path.name == "checkpoint.json" and halt == VALIDATION_FAILURE:
                    continue
                with self.subTest(file=path.name, halt=halt):
                    atomic_json(path, {**json.loads(raw), "halted": halt})
                    with self.assertRaisesRegex(DataError, "campaign_not_ready"):
                        self.capture()
                    path.write_bytes(raw)
        self.assertFalse(self.output.exists())

    def test_uncertain_or_failed_attempts_cannot_publish(self):
        path = self.case.campaign.root / "requests.json"
        original = read_json(path)
        for outcome in ("reserved", "failed"):
            ledger = deepcopy(original)
            ledger["attempts"][-1]["outcome"] = outcome
            atomic_json(path, ledger)
            with self.assertRaisesRegex(DataError, "campaign_not_ready"):
                self.capture()
        self.assertFalse(self.output.exists())

    def test_frozen_disposition_and_failure_bytes_are_required(self):
        self.capture()
        for label in ("collection_disposition", "quarantine_failure"):
            path = self.frozen(label)
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            with self.assertRaisesRegex(DataError, "file_changed"):
                read_evaluation_snapshot(self.output)
            path.unlink()
            with self.assertRaises(DataError):
                read_evaluation_snapshot(self.output)
            path.write_bytes(raw)

    def test_frozen_validation_rechecks_failure_and_hold_bindings(self):
        self.capture()
        originals = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        for kind in ("failure", "hold", "missing_disposition", "gate", "halt", "batch", "attempt"):
            with self.subTest(kind=kind):
                manifest = read_json(self.frozen("input_manifest"))
                changes = {}
                if kind == "failure":
                    failure = {**self.case.failure, "failure_sha256": "0" * 64}
                    decision = {**self.case.decision, "failure": failure}
                    changes.update(collection_disposition=decision, quarantine_failure=failure)
                    # Hash the exact atomic_json representation after saving it.
                    atomic_json(self.frozen("collection_disposition"), decision)
                    manifest.update(collection_disposition_sha256=hashlib.sha256(
                        self.frozen("collection_disposition").read_bytes()).hexdigest(),
                        quarantine_failure_sha256=digest(failure))
                elif kind == "hold":
                    registry = read_json(self.frozen("holds"))
                    del registry["cases"][str(self.mid)]
                    changes["holds"] = registry
                    manifest["holds_sha256"] = digest(registry)
                elif kind == "missing_disposition":
                    del manifest["collection_disposition_sha256"]
                elif kind == "gate":
                    gate = read_json(self.frozen("gate"))
                    gate["real_comparison_allowed"] = True
                    changes["gate"] = gate
                    manifest["gate_sha256"] = digest(gate)
                elif kind == "halt":
                    changes["checkpoint"] = {**read_json(self.frozen("checkpoint")), "halted": "http_429"}
                elif kind == "batch":
                    changes["batch"] = {**read_json(self.frozen("batch")), "workflow_halted": True}
                    atomic_json(self.frozen("batch"), changes["batch"])
                    manifest["batch_sha256"] = hashlib.sha256(self.frozen("batch").read_bytes()).hexdigest()
                else:
                    ledger = read_json(self.frozen("ledger"))
                    ledger["attempts"][-1]["outcome"] = "reserved"
                    changes["ledger"] = ledger
                    manifest["ledger_sha256"] = digest(ledger)
                self.reseal({**changes, "input_manifest": manifest})
                with self.assertRaises(DataError):
                    read_evaluation_snapshot(self.output)
                for path, raw in originals.items():
                    path.write_bytes(raw)

    def test_changed_frozen_source_cannot_reuse_a_bound_disposition(self):
        self.capture()
        originals = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        for kind in ("fixture", "body", "failure"):
            with self.subTest(kind=kind):
                manifest = read_json(self.frozen("input_manifest"))
                snapshots, changes = [], {}
                for index, pin in enumerate(manifest["source_files"]):
                    label = "source:" + str(index)
                    source = read_json(self.frozen(label))
                    changed = False
                    if kind == "fixture" and source["endpoint"].endswith("/matches"):
                        for fixture in source["body"]["data"]:
                            if fixture["id"] == self.mid:
                                fixture["date"] = "2025-08-17T15:00:00Z"
                                changed = True
                    elif source["endpoint"].endswith("/box-score/" + str(self.mid)):
                        if kind == "body":
                            source["body"][1]["players"][0]["minutesPlayed"] = 42
                            changed = True
                        elif kind == "failure":
                            source["body"][0]["players"][0]["statistics"]["interceptionsTotal"] = 1
                            del source["body"][0]["players"][0]["statistics"]["tacklesTotal"]
                            changed = True
                    if changed:
                        source["stored_body_sha256"] = digest(source["body"])
                        changes[label] = source
                        atomic_json(self.frozen(label), source)
                        pin["sha256"] = hashlib.sha256(self.frozen(label).read_bytes()).hexdigest()
                    snapshot = prepare_snapshot(source, pin["source_file"])
                    pin["snapshot_id"] = snapshot["snapshot_id"]
                    snapshots.append(snapshot)
                ledger = read_json(self.frozen("ledger"))
                by_request = {s["request_id"]: s for s in snapshots}
                for attempt in ledger["attempts"]:
                    attempt["snapshot_id"] = by_request[attempt["request_id"]]["stored_body_sha256"]
                manifest["ledger_sha256"] = digest(ledger)
                manifest["snapshots_sha256"] = digest(sorted((s["snapshot_id"], s["source_file"]) for s in snapshots))
                self.reseal({**changes, "ledger": ledger, "input_manifest": manifest})
                with self.assertRaisesRegex(DataError, "disposition_mismatch"):
                    read_evaluation_snapshot(self.output)
                for path, raw in originals.items():
                    path.write_bytes(raw)


if __name__ == "__main__":
    unittest.main()
