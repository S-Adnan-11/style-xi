"""Read-only model bundles and an operator-owned activation register.

Trust lives outside the bundle. Neither uploads nor bundle metadata can grant a
capability. Numeric model state is JSON; no executable object is deserialized.
"""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

from .storage import DataError, atomic_json, canonical, digest, exclusive

MAX_BUNDLE_BYTES = 64 * 1024 * 1024
MAX_TRUST_BYTES = 1024 * 1024
MAX_POINTER_BYTES = 32768
CAPABILITIES = frozenset({"profiles", "retrieval", "clusters", "historical", "export"})
HEX = re.compile(r"[0-9a-f]{64}\Z")
SLUG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}\Z")


def _require(condition, code):
    if not condition:
        raise DataError("artifact_" + code)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate_json_key")
        result[key] = value
    return result


def bounded_json(raw, *, maximum=MAX_BUNDLE_BYTES):
    """Bound the byte and nesting cost before JSON parsing."""
    _require(isinstance(raw, bytes) and 0 < len(raw) <= maximum, "size_limit")
    depth, quoted, escaped = 0, False, False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            _require(depth <= 24, "nesting_limit")
        elif byte in (93, 125):
            depth -= 1
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        canonical(value)
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise DataError("artifact_invalid_json") from None
    _require(isinstance(value, dict), "object_required")
    return value


def _plain_path(path):
    path = Path(path).absolute()
    _require(not any(p.is_symlink() for p in (path, *path.parents)), "symlink_path")
    return path


def _relative(root, value):
    _require(isinstance(value, str) and value != "", "invalid_path")
    parts = PurePosixPath(value)
    _require(not parts.is_absolute() and not PureWindowsPath(value).drive
             and "\\" not in value and ".." not in parts.parts
             and ":" not in value, "invalid_path")
    path = _plain_path(root.joinpath(*parts.parts))
    _require(path.resolve().is_relative_to(root.resolve()) and path != root, "path_escape")
    return path


def _read(path, maximum):
    path = _plain_path(path)
    try:
        _require(path.is_file() and path.stat().st_size <= maximum, "missing_or_oversized_file")
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
        _require(len(raw) <= maximum, "size_limit")
        return raw
    except OSError:
        raise DataError("artifact_unreadable") from None


def read_document(path, *, maximum=MAX_BUNDLE_BYTES):
    return bounded_json(_read(path, maximum), maximum=maximum)


def _validate_bundle(bundle, *, held_matches=()):
    from .model import validate_model
    from .periods import index_periods
    fields = {"schema_version", "kind", "dataset_id", "periods", "model", "model_card",
              "dataset_card", "assets"}
    _require(isinstance(bundle, dict) and set(bundle) == fields
             and type(bundle["schema_version"]) is int and bundle["schema_version"] == 1
             and bundle["kind"] == "style_xi_model_bundle", "schema")
    _require(isinstance(bundle["dataset_id"], str) and SLUG.fullmatch(bundle["dataset_id"]), "dataset_id")
    _require(isinstance(bundle["periods"], list) and 1 <= len(bundle["periods"]) <= 20000, "period_count")
    periods = index_periods(bundle["periods"])
    validate_model(bundle["model"])
    training = bundle["model"]["training"]
    _require(all(key in periods for key in training["period_ids"]), "training_period_missing")
    training_rows = [periods[key] for key in training["period_ids"]]
    _require(digest(training_rows) == training["periods_sha256"]
             and len({row["person_id"] for row in training_rows}) == training["person_count"],
             "training_population_mismatch")
    for key in ("model_card", "dataset_card"):
        _require(isinstance(bundle[key], dict) and len(canonical(bundle[key])) <= 131072, "card")
    _require(isinstance(bundle["assets"], list) and len(bundle["assets"]) <= len(periods), "assets")
    if bundle["assets"]:
        from .assets import validate_manifest
        validate_manifest({"schema_version": 1, "kind": "style_xi_portraits", "assets": bundle["assets"]})
        persons = {row["person_id"] for row in periods.values()}
        _require(all(asset["person_id"] in persons for asset in bundle["assets"]), "asset_identity_mismatch")
    holds = set()
    for hold in held_matches:
        _require(isinstance(hold, dict) and set(hold) == {"provider", "match_id"}
                 and isinstance(hold["provider"], str) and type(hold["match_id"]) is int,
                 "hold_policy")
        holds.add((hold["provider"], hold["match_id"]))
    for period in periods.values():
        _require(not any((period["identity"]["provider"], mid) in holds
                         for mid in period["source_matches"]), "held_contribution")
    return deepcopy(bundle)


def validate_bundle(bundle, *, held_matches=()):
    try:
        return _validate_bundle(bundle, held_matches=held_matches)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise DataError("artifact_malformed_bundle") from None


def make_bundle(dataset_id, periods, model, *, model_card, dataset_card, assets=()):
    _require(isinstance(periods, (list, tuple)) and isinstance(assets, (list, tuple)), "invalid_bundle_inputs")
    bundle = {"schema_version": 1, "kind": "style_xi_model_bundle", "dataset_id": dataset_id,
              "periods": list(periods), "model": model, "model_card": model_card,
              "dataset_card": dataset_card, "assets": list(assets)}
    return validate_bundle(bundle)


def publish_candidate(bundle, destination, *, asset_source=None):
    """Reserve a new directory and write READY last. Existing versions never change."""
    bundle = validate_bundle(bundle)
    destination = _plain_path(destination)
    raw = canonical(bundle) + b"\n"
    _require(len(raw) <= MAX_BUNDLE_BYTES, "size_limit")
    try:
        destination.mkdir(parents=False, exist_ok=False)
    except FileExistsError:
        raise DataError("artifact_destination_exists") from None
    with (destination / "bundle.json").open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    # Validate the bytes that reached disk, before making the candidate visible.
    saved = _read(destination / "bundle.json", MAX_BUNDLE_BYTES)
    validate_bundle(bounded_json(saved))
    if asset_source is not None and bundle["assets"]:
        from .assets import load_portrait, store_portrait
        source = _plain_path(asset_source)
        (destination / "assets").mkdir()
        for asset in bundle["assets"]:
            raw_asset = load_portrait(source, asset, asset["person_id"])
            if raw_asset is not None:
                store_portrait(destination / "assets", asset, raw_asset)
    receipt = {"schema_version": 1, "sha256": hashlib.sha256(saved).hexdigest(),
               "model_sha256": digest(bundle["model"]), "periods_sha256": digest(bundle["periods"])}
    atomic_json(destination / "READY.json", receipt)
    return receipt


class ArtifactStore:
    """An operator passes the trust file and an independently retained digest."""

    def __init__(self, trust_file, expected_sha256):
        _require(isinstance(expected_sha256, str) and HEX.fullmatch(expected_sha256), "external_digest_required")
        self.trust_file = _plain_path(trust_file)
        self.expected_sha256 = expected_sha256

    def trust(self):
        raw = _read(self.trust_file, MAX_TRUST_BYTES)
        _require(hashlib.sha256(raw).hexdigest() == self.expected_sha256, "trust_digest_mismatch")
        trust = bounded_json(raw, maximum=MAX_TRUST_BYTES)
        _require(set(trust) == {"schema_version", "kind", "artifacts", "held_matches"}
                 and type(trust["schema_version"]) is int and trust["schema_version"] == 1
                 and trust["kind"] == "style_xi_operator_trust"
                 and isinstance(trust["artifacts"], dict) and len(trust["artifacts"]) <= 100,
                 "trust_schema")
        _require(isinstance(trust["held_matches"], list) and len(trust["held_matches"]) <= 10000,
                 "hold_policy")
        for artifact_id, entry in trust["artifacts"].items():
            _require(isinstance(artifact_id, str) and SLUG.fullmatch(artifact_id), "register_id")
            fields = {"directory", "sha256", "model_sha256", "periods_sha256", "capabilities",
                      "revoked", "decision", "evidence_sha256"}
            _require(isinstance(entry, dict) and fields <= set(entry)
                     and set(entry) - fields <= {"hold_watch", "asset_watch"}, "register_entry")
            _relative(self.trust_file.parent, entry["directory"])
            _require(all(isinstance(entry[k], str) and HEX.fullmatch(entry[k]) for k in
                         ("sha256", "model_sha256", "periods_sha256", "evidence_sha256")), "register_digest")
            _require(isinstance(entry["capabilities"], list)
                     and all(isinstance(item, str) for item in entry["capabilities"])
                     and len(entry["capabilities"]) == len(set(entry["capabilities"]))
                     and set(entry["capabilities"]) <= CAPABILITIES and type(entry["revoked"]) is bool
                     and isinstance(entry["decision"], str)
                     and entry["decision"] in {"fictional", "private_statistical_style"}, "register_policy")
            for name in ("hold_watch", "asset_watch"):
                watch = entry.get(name)
                if watch is not None:
                    _require(isinstance(watch, dict) and set(watch) == {"path", "sha256"}
                             and isinstance(watch["sha256"], str) and HEX.fullmatch(watch["sha256"]), "review_watch_schema")
                    _relative(self.trust_file.parent, watch["path"])
        return trust

    def _allowed(self, trust, artifact_id, capability):
        _require(isinstance(artifact_id, str) and artifact_id in trust["artifacts"], "unregistered")
        entry = trust["artifacts"][artifact_id]
        _require(not entry["revoked"], "revoked")
        _require(capability in entry["capabilities"], "capability_unavailable")
        for name, code in (("hold_watch", "hold_policy_changed"), ("asset_watch", "asset_policy_changed")):
            watch = entry.get(name)
            if watch is not None:
                raw = _read(_relative(self.trust_file.parent, watch["path"]), MAX_TRUST_BYTES)
                _require(hashlib.sha256(raw).hexdigest() == watch["sha256"], code)
        return entry

    def check_allowed(self, artifact_id, *, capability="profiles"):
        """Recheck external withdrawal evidence even when bundle values are cached."""
        return deepcopy(self._allowed(self.trust(), artifact_id, capability))

    def load(self, artifact_id, *, capability="profiles"):
        trust = self.trust()
        entry = self._allowed(trust, artifact_id, capability)
        directory = _relative(self.trust_file.parent, entry["directory"])
        receipt = bounded_json(_read(directory / "READY.json", 4096), maximum=4096)
        raw = _read(directory / "bundle.json", MAX_BUNDLE_BYTES)
        _require(hashlib.sha256(raw).hexdigest() == entry["sha256"] == receipt.get("sha256"), "content_digest_mismatch")
        bundle = validate_bundle(bounded_json(raw), held_matches=trust["held_matches"])
        _require(digest(bundle["model"]) == entry["model_sha256"] == receipt.get("model_sha256")
                 and digest(bundle["periods"]) == entry["periods_sha256"] == receipt.get("periods_sha256"), "component_digest_mismatch")
        return bundle

    def _pointer(self):
        trust = self.trust()  # Re-read even on a warm session.
        pointer = read_document(self.trust_file.parent / "active.json", maximum=MAX_POINTER_BYTES)
        _require(set(pointer) == {"schema_version", "active", "previous"}
                 and type(pointer["schema_version"]) is int and pointer["schema_version"] == 1,
                 "active_schema")
        for field in ("active", "previous"):
            value = pointer[field]
            if field == "previous" and value is None:
                continue
            ids = [value] if isinstance(value, str) else value
            _require(isinstance(ids, list) and 1 <= len(ids) <= 100
                     and all(isinstance(item, str) and item in trust["artifacts"] for item in ids)
                     and len(ids) == len(set(ids)), "active_schema")
        return pointer

    def active_ids(self):
        value = self._pointer()["active"]
        return [value] if isinstance(value, str) else list(value)

    def active_id(self):
        ids = self.active_ids()
        _require(len(ids) == 1, "multiple_active_packs_choose_one")
        return ids[0]

    def load_active(self, *, capability="profiles"):
        return self.load(self.active_id(), capability=capability)

    def activate(self, artifact_id):
        _require(isinstance(artifact_id, str) and SLUG.fullmatch(artifact_id), "activation_id")
        return self._activate(artifact_id)

    def activate_many(self, artifact_ids):
        _require(isinstance(artifact_ids, list) and 1 <= len(artifact_ids) <= 100
                 and all(isinstance(item, str) for item in artifact_ids)
                 and len(set(artifact_ids)) == len(artifact_ids), "activation_set")
        return self._activate(list(artifact_ids))

    def _activate(self, value):
        with exclusive(self.trust_file.parent / "activation.lock"):
            ids = [value] if isinstance(value, str) else value
            for artifact_id in ids:
                self.load(artifact_id)
            pointer_file = self.trust_file.parent / "active.json"
            previous = self._pointer()["active"] if pointer_file.exists() else None
            planned = {"schema_version": 1, "active": value, "previous": previous}
            _require(len(canonical(planned)) + 1 <= MAX_POINTER_BYTES, "active_size_limit")
            atomic_json(pointer_file, planned)
        return value

    def rollback(self):
        with exclusive(self.trust_file.parent / "activation.lock"):
            pointer = self._pointer()
            target = pointer.get("previous")
            for artifact_id in ([target] if isinstance(target, str) else target or []):
                self.load(artifact_id)
            _require(target is not None, "no_previous_activation")
            atomic_json(self.trust_file.parent / "active.json", {
                "schema_version": 1, "active": target, "previous": pointer["active"]})
        return target

    def restore(self, artifact_id, destination):
        """Verify an approved backup and create a fresh candidate, without overwriting."""
        bundle = self.load(artifact_id)
        entry = self.trust()["artifacts"][artifact_id]
        source = _relative(self.trust_file.parent, entry["directory"]) / "assets"
        return publish_candidate(bundle, destination, asset_source=source)
