"""Trust, interruption and recovery checks using invented model inputs."""

from copy import deepcopy
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

from examples.train_style_demo import build_demo
from style_xi.artifacts import (ArtifactStore, MAX_POINTER_BYTES, bounded_json,
                                publish_candidate, read_document, validate_bundle)
from style_xi.operator import main as operator_main
from style_xi.storage import DataError, atomic_json, digest


class ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = build_demo()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        receipt = publish_candidate(self.bundle, self.root / "first")
        self.trust = {"schema_version": 1, "kind": "style_xi_operator_trust", "held_matches": [],
                      "artifacts": {"first": {"directory": "first", **{k: receipt[k] for k in
                          ("sha256", "model_sha256", "periods_sha256")},
                          "capabilities": ["profiles", "retrieval", "clusters", "export"],
                          "revoked": False, "decision": "fictional", "evidence_sha256": "1" * 64}}}
        self.trust_file = self.root / "trust.json"
        self.store = self.write_trust()

    def write_trust(self):
        atomic_json(self.trust_file, self.trust)
        return ArtifactStore(self.trust_file, hashlib.sha256(self.trust_file.read_bytes()).hexdigest())

    def test_exact_trust_fixed_inference_and_restore(self):
        self.store.activate("first")
        loaded = self.store.load_active(capability="retrieval")
        self.assertEqual(digest(loaded), digest(self.bundle))
        restored = self.store.restore("first", self.root / "restored")
        self.assertEqual(restored["sha256"], self.trust["artifacts"]["first"]["sha256"])
        self.assertEqual((self.root / "first" / "bundle.json").read_bytes(),
                         (self.root / "restored" / "bundle.json").read_bytes())

    def test_failed_activation_preserves_last_good_and_rollback(self):
        self.store.activate("first")
        original = (self.root / "active.json").read_bytes()
        with self.assertRaises(DataError):
            self.store.activate("unregistered")
        self.assertEqual((self.root / "active.json").read_bytes(), original)
        receipt = publish_candidate(self.bundle, self.root / "second")
        self.trust["artifacts"]["second"] = {**self.trust["artifacts"]["first"],
                                              **receipt, "directory": "second"}
        self.trust["artifacts"]["second"].pop("schema_version")
        self.store = self.write_trust()
        self.store.activate("second")
        self.assertEqual(self.store.active_id(), "second")
        self.assertEqual(self.store.rollback(), "first")
        self.assertEqual(digest(self.store.load_active()), digest(self.bundle))

    def test_multiple_active_packs_switch_atomically_and_rollback_as_a_set(self):
        self.trust["artifacts"]["second"] = deepcopy(self.trust["artifacts"]["first"])
        self.store = self.write_trust()
        self.store.activate("first")
        original = (self.root / "active.json").read_bytes()
        with self.assertRaises(DataError):
            self.store.activate_many(["first", "unregistered"])
        self.assertEqual((self.root / "active.json").read_bytes(), original)
        self.store.activate_many(["first", "second"])
        self.assertEqual(self.store.active_ids(), ["first", "second"])
        self.assertEqual(self.store.rollback(), "first")
        self.assertEqual(self.store.active_ids(), ["first"])

    def test_invalid_singular_activation_preserves_last_good_pointer(self):
        self.store.activate("first")
        before = (self.root / "active.json").read_bytes()
        for requested in ([], None, ["first"], {}, True, 17, "", "../first"):
            with self.subTest(requested=requested), self.assertRaises(DataError):
                self.store.activate(requested)
            self.assertEqual((self.root / "active.json").read_bytes(), before)
            self.assertEqual(self.store.active_ids(), ["first"])

    def test_maximum_long_activation_sets_and_previous_set_roundtrip(self):
        names = [f"pack-{number:03d}-" + "a" * 87 for number in range(100)]
        template = self.trust["artifacts"]["first"]
        self.trust["artifacts"] = {name: deepcopy(template) for name in names}
        self.store = self.write_trust()
        replacement = list(reversed(names))
        # Bundle verification has separate coverage. Isolate the complete pointer
        # envelope: both active and previous contain the largest valid ID set.
        with patch.object(self.store, "load", return_value=self.bundle):
            self.store.activate_many(names)
            self.store.activate_many(replacement)
            self.assertEqual(self.store.active_ids(), replacement)
            pointer = read_document(self.root / "active.json", maximum=MAX_POINTER_BYTES)
            self.assertEqual(pointer["previous"], names)
            size = (self.root / "active.json").stat().st_size
            self.assertGreater(size, 4096)
            self.assertLessEqual(size, MAX_POINTER_BYTES)
            self.assertEqual(self.store.rollback(), names)
            self.assertEqual(self.store.active_ids(), names)
            restored = read_document(self.root / "active.json", maximum=MAX_POINTER_BYTES)
            self.assertEqual(restored["previous"], replacement)

    def test_malformed_expected_hash_trust_decision_is_a_data_error(self):
        self.store.activate("first")
        before = (self.root / "active.json").read_bytes()
        for decision in ([], {}, None, True, 17):
            self.trust["artifacts"]["first"]["decision"] = decision
            store = self.write_trust()
            with self.subTest(decision=decision), self.assertRaises(DataError):
                store.trust()
            self.assertEqual((self.root / "active.json").read_bytes(), before)
        self.trust["artifacts"]["first"]["decision"] = "fictional"
        self.store = self.write_trust()
        self.assertEqual(self.store.active_ids(), ["first"])

    def test_operator_null_periods_fails_redacted_without_creating_a_candidate(self):
        paths = {name: self.root / (name + ".json") for name in ("periods", "model", "cards")}
        atomic_json(paths["periods"], {"periods": None, "diagnostic": "untrusted-payload-sentinel"})
        atomic_json(paths["model"], self.bundle["model"])
        atomic_json(paths["cards"], {"model_card": self.bundle["model_card"],
                                   "dataset_card": self.bundle["dataset_card"]})
        destination = self.root / "invalid-candidate"
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as failure:
            operator_main(["build", "--periods", str(paths["periods"]), "--model", str(paths["model"]),
                           "--cards", str(paths["cards"]), "--dataset-id", "fictional-invalid-input",
                           "--destination", str(destination)])
        self.assertEqual(failure.exception.code, 2)
        self.assertFalse(destination.exists())
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(stderr.getvalue().strip())
        for forbidden in (str(self.root), "untrusted-payload-sentinel", "Traceback", "NoneType"):
            self.assertNotIn(forbidden, stderr.getvalue())

    def test_oversized_operator_document_is_rejected_before_opening_the_file(self):
        path = self.root / "oversized.json"
        path.write_bytes(b'{"payload":"' + b"x" * 64 + b'"}')
        with patch.object(Path, "open", side_effect=AssertionError("oversized input was opened")):
            with self.assertRaises(DataError):
                read_document(path, maximum=32)

    def test_changed_trust_invalidates_existing_session(self):
        self.store.activate("first")
        old_store = self.store
        self.trust["artifacts"]["first"]["revoked"] = True
        self.store = self.write_trust()
        with self.assertRaisesRegex(DataError, "trust_digest_mismatch"):
            old_store.load_active()
        with self.assertRaisesRegex(DataError, "revoked"):
            self.store.load_active()

    def test_external_hold_change_withdraws_only_the_affected_pack(self):
        watch = self.root / "holds.json"
        watch.write_bytes(b'{"held":[]}')
        self.trust["artifacts"]["first"]["hold_watch"] = {
            "path": "holds.json", "sha256": hashlib.sha256(watch.read_bytes()).hexdigest()}
        self.trust["artifacts"]["unrelated"] = {**self.trust["artifacts"]["first"]}
        self.trust["artifacts"]["unrelated"].pop("hold_watch")
        self.store = self.write_trust()
        self.store.check_allowed("first")
        watch.write_bytes(b'{"held":[123]}')
        with self.assertRaisesRegex(DataError, "hold_policy_changed"):
            self.store.check_allowed("first")
        with self.assertRaisesRegex(DataError, "hold_policy_changed"):
            self.store.load("first")
        self.assertEqual(self.store.load("unrelated")["dataset_id"], self.bundle["dataset_id"])

    def test_asset_rights_change_invalidates_a_warm_permission_check(self):
        path = self.root / "asset-review.json"
        path.write_bytes(b'{"status":"approved"}')
        self.trust["artifacts"]["first"]["asset_watch"] = {
            "path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.store = self.write_trust()
        self.store.check_allowed("first")
        path.write_bytes(b'{"status":"revoked"}')
        with self.assertRaisesRegex(DataError, "asset_policy_changed"):
            self.store.check_allowed("first")

    def test_external_digest_and_hold_policy_are_not_bundle_authority(self):
        with self.assertRaises(DataError):
            ArtifactStore(self.trust_file, "")
        hold = {"provider": self.bundle["periods"][0]["identity"]["provider"],
                "match_id": self.bundle["periods"][0]["source_matches"][0]}
        with self.assertRaisesRegex(DataError, "held_contribution"):
            validate_bundle(self.bundle, held_matches=[hold])
        with self.assertRaisesRegex(DataError, "capability_unavailable"):
            self.store.load("first", capability="historical")

    def test_training_population_cannot_disappear_or_change_behind_serving_rows(self):
        altered = deepcopy(self.bundle)
        training_id = altered["model"]["training"]["period_ids"][0]
        altered["periods"] = [p for p in altered["periods"] if p["period_id"] != training_id]
        with self.assertRaisesRegex(DataError, "training_period_missing"):
            validate_bundle(altered)
        altered = deepcopy(self.bundle)
        training = next(p for p in altered["periods"] if p["period_id"] == training_id)
        training["features"]["passes_per_90"] += 1
        with self.assertRaisesRegex(DataError, "training_population_mismatch"):
            validate_bundle(altered)

    def test_portrait_publication_and_restore_create_contained_asset_roots(self):
        from style_xi.assets import load_portrait, store_portrait
        buffer = io.BytesIO()
        Image.new("RGB", (48, 64), "#25354a").save(buffer, format="PNG")
        raw = buffer.getvalue()
        sha = hashlib.sha256(raw).hexdigest()
        asset = {"asset_id": "fictional-portrait", "person_id": self.bundle["periods"][0]["person_id"],
                 "source_url": "https://portraits.example.test/photo.png",
                 "source_page": "https://portraits.example.test/source", "creator": "Invented photographer",
                 "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
                 "attribution": "Invented photographer / CC BY 4.0", "retrieved_at": "2026-12-03T12:00:00Z",
                 "sha256": sha, "file_name": sha + ".raster", "width": 48, "height": 64, "format": "PNG",
                 "status": "approved", "export_allowed": True, "portrait_date": None}
        source = self.root / "portrait-source"
        source.mkdir()
        store_portrait(source, asset, raw)
        packet = deepcopy(self.bundle)
        packet["assets"] = [asset]
        receipt = publish_candidate(packet, self.root / "with-portrait", asset_source=source)
        self.assertTrue((self.root / "with-portrait/READY.json").is_file())
        self.assertEqual(load_portrait(self.root / "with-portrait/assets", asset, asset["person_id"]), raw)
        self.trust["artifacts"]["first"].update({k: receipt[k] for k in ("sha256", "model_sha256", "periods_sha256")})
        self.trust["artifacts"]["first"]["directory"] = "with-portrait"
        self.store = self.write_trust()
        self.store.restore("first", self.root / "restored-portrait")
        self.assertEqual(load_portrait(self.root / "restored-portrait/assets", asset, asset["person_id"]), raw)

    def test_tampering_incomplete_candidates_and_no_overwrite(self):
        self.store.activate("first")
        path = self.root / "first" / "bundle.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(DataError, "content_digest_mismatch"):
            self.store.load_active()
        with self.assertRaisesRegex(DataError, "destination_exists"):
            publish_candidate(self.bundle, self.root / "first")
        with patch("style_xi.artifacts.atomic_json", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                publish_candidate(self.bundle, self.root / "incomplete")
        self.assertFalse((self.root / "incomplete" / "READY.json").exists())

    def test_traversal_and_user_json_fail_closed(self):
        for directory in ("../escape", "C:/escape", "\\\\server\\share", "first/../first"):
            with self.subTest(directory=directory):
                self.trust["artifacts"]["first"]["directory"] = directory
                store = self.write_trust()
                with self.assertRaises(DataError):
                    store.load("first")
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}', b'[]', b'\xff',
                    b'{"a":' + b'[' * 30 + b'0' + b']' * 30 + b'}'):
            with self.subTest(raw=raw[:30]), self.assertRaises(DataError):
                bounded_json(raw)
        with self.assertRaises(DataError):
            bounded_json(b'{"a":1}', maximum=3)


if __name__ == "__main__":
    unittest.main()
