"""Bounded, portable scouting notes. Importing a workspace grants no authority."""

from copy import deepcopy
from datetime import date
from html import escape
import json
import re
import unicodedata

from .normalize import PROFILE_IDENTITY, positive_id
from .storage import DataError, canonical, digest

MAX_BYTES = 1024 * 1024
MAX_ENTRIES = 250
MAX_LISTS = 50
MAX_LIST_NAME = 80
MAX_NOTE = 2000
MAX_DEPTH = 10
ENTRY_KEYS = {
    "period_id", "dataset_id", "model_id", "identity", "period_start", "period_end",
    "spell_id", "person_id", "player_name", "team_name", "season_label", "note",
}


def _text(value, maximum, *, multiline=False, empty=False):
    if not isinstance(value, str) or len(value) > maximum or (not empty and not value.strip()):
        raise DataError("workspace_invalid_text")
    if any((unicodedata.category(ch) in ("Cc", "Cs", "Cf")
            and not (multiline and ch in "\n\t")) for ch in value):
        raise DataError("workspace_invalid_text")
    return value


def _name(value):
    _text(value, MAX_LIST_NAME)
    if value != value.strip():
        raise DataError("workspace_list_name_whitespace")
    return value


def _identity(value):
    if not isinstance(value, dict) or set(value) != set(PROFILE_IDENTITY):
        raise DataError("workspace_invalid_identity")
    _text(value["provider"], 80)
    if (not all(positive_id(value[key]) for key in ("competition_id", "team_id", "player_id"))
            or type(value["season"]) is not int or not 0 <= value["season"] <= 2**31 - 1
            or value["stage"] not in ("regular", "playoff")):
        raise DataError("workspace_invalid_identity")


def _entry(entry):
    if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
        raise DataError("workspace_invalid_entry_schema")
    _identity(entry["identity"])
    for key in ("period_id", "dataset_id", "model_id", "spell_id", "person_id"):
        _text(entry[key], 256)
    for key in ("player_name", "team_name", "season_label"):
        _text(entry[key], 200)
    _text(entry["note"], MAX_NOTE, multiline=True, empty=True)
    try:
        start, end = (date.fromisoformat(entry[key]) for key in ("period_start", "period_end"))
        if (start > end or start.isoformat() != entry["period_start"]
                or end.isoformat() != entry["period_end"]):
            raise ValueError()
    except (ValueError, TypeError):
        raise DataError("workspace_invalid_period") from None
    expected = digest({key: entry[key] for key in ("identity", "period_start", "period_end", "spell_id")})
    if entry["period_id"] != expected:
        raise DataError("workspace_period_identity_mismatch")


def _depth(value, depth=0):
    if depth > MAX_DEPTH:
        raise DataError("workspace_nesting_limit")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise DataError("workspace_invalid_key")
            _depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _depth(child, depth + 1)
    elif value is not None and type(value) not in (str, int, float, bool):
        raise DataError("workspace_invalid_value")


def validate_workspace(workspace):
    """Return a detached validated value; never mutate the supplied session state."""
    _depth(workspace)
    if (not isinstance(workspace, dict) or set(workspace) != {"schema_version", "kind", "lists"}
            or type(workspace["schema_version"]) is not int or workspace["schema_version"] != 1
            or workspace["kind"] != "style_xi_workspace" or not isinstance(workspace["lists"], list)
            or not 1 <= len(workspace["lists"]) <= MAX_LISTS):
        raise DataError("workspace_unsupported_schema")
    names, count = set(), 0
    for shortlist in workspace["lists"]:
        if not isinstance(shortlist, dict) or set(shortlist) != {"name", "entries"}:
            raise DataError("workspace_invalid_list_schema")
        name = _name(shortlist["name"])
        normalized = unicodedata.normalize("NFC", name).casefold()
        if normalized in names:
            raise DataError("workspace_duplicate_list_name")
        names.add(normalized)
        if not isinstance(shortlist["entries"], list):
            raise DataError("workspace_invalid_entries")
        count += len(shortlist["entries"])
        if count > MAX_ENTRIES:
            raise DataError("workspace_entry_limit")
        ids = set()
        for entry in shortlist["entries"]:
            _entry(entry)
            if entry["period_id"] in ids:
                raise DataError("workspace_duplicate_entry")
            ids.add(entry["period_id"])
    try:
        raw = canonical(workspace)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise DataError("workspace_invalid_json_value") from None
    if len(raw) + 1 > MAX_BYTES:
        raise DataError("workspace_byte_limit")
    return deepcopy(workspace)


def new_workspace(name="Shortlist"):
    return validate_workspace({"schema_version": 1, "kind": "style_xi_workspace",
                               "lists": [{"name": name, "entries": []}]})


def make_entry(period, dataset_id, model_id, note=""):
    """Save identity and display context, never a distance or imported model state."""
    entry = {key: deepcopy(period[key]) for key in (
        "period_id", "identity", "period_start", "period_end", "spell_id", "person_id",
        "player_name", "team_name", "season_label")}
    entry.update(dataset_id=dataset_id, model_id=model_id, note=note)
    _entry(entry)
    return entry


def _list(workspace, name):
    for shortlist in workspace["lists"]:
        if shortlist["name"] == name:
            return shortlist
    raise DataError("workspace_list_not_found")


def create_list(workspace, name):
    result = validate_workspace(workspace)
    result["lists"].append({"name": name, "entries": []})
    return validate_workspace(result)


def rename_list(workspace, name, new_name):
    result = validate_workspace(workspace)
    _list(result, name)["name"] = new_name
    return validate_workspace(result)


def add_entry(workspace, list_name, entry):
    result = validate_workspace(workspace)
    _entry(entry)
    shortlist = _list(result, list_name)
    if not any(item["period_id"] == entry["period_id"] for item in shortlist["entries"]):
        shortlist["entries"].append(deepcopy(entry))
    return validate_workspace(result)


def update_note(workspace, list_name, period_id, note):
    result = validate_workspace(workspace)
    _text(note, MAX_NOTE, multiline=True, empty=True)
    for entry in _list(result, list_name)["entries"]:
        if entry["period_id"] == period_id:
            entry["note"] = note
            return validate_workspace(result)
    raise DataError("workspace_entry_not_found")


def _undo(before, after):
    return {"schema_version": 1, "after_sha256": digest(after), "before": before}


def remove_entry(workspace, list_name, period_id):
    before = validate_workspace(workspace)
    result = deepcopy(before)
    shortlist = _list(result, list_name)
    found = [entry for entry in shortlist["entries"] if entry["period_id"] == period_id]
    if not found:
        raise DataError("workspace_entry_not_found")
    shortlist["entries"] = [entry for entry in shortlist["entries"] if entry["period_id"] != period_id]
    return result, _undo(before, result)


def clear_list(workspace, list_name):
    before = validate_workspace(workspace)
    result = deepcopy(before)
    _list(result, list_name)["entries"] = []
    return result, _undo(before, result)


def restore(workspace, token):
    current = validate_workspace(workspace)
    if (not isinstance(token, dict) or set(token) != {"schema_version", "after_sha256", "before"}
            or type(token["schema_version"]) is not int or token["schema_version"] != 1
            or token["after_sha256"] != digest(current)):
        raise DataError("workspace_undo_is_stale")
    return validate_workspace(token["before"])


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DataError("workspace_duplicate_json_key")
        result[key] = value
    return result


def parse_workspace(raw):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_BYTES:
        raise DataError("workspace_byte_limit")
    try:
        value = json.loads(bytes(raw).decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise DataError("workspace_invalid_json") from None
    return validate_workspace(value)


def preview_import(raw, available_period_ids=()):
    workspace = parse_workspace(raw)
    available = set(available_period_ids)
    stale = [{"list_name": shortlist["name"], "period_id": entry["period_id"],
              "player_name": entry["player_name"]}
             for shortlist in workspace["lists"] for entry in shortlist["entries"]
             if entry["period_id"] not in available]
    return {"workspace": workspace, "list_count": len(workspace["lists"]),
            "entry_count": sum(len(item["entries"]) for item in workspace["lists"]),
            "stale_entries": stale}


def import_workspace(current, raw):
    """Atomic replacement value. Callers assign it only after explicit preview acceptance."""
    validate_workspace(current)
    return parse_workspace(raw)


def export_workspace(workspace):
    return canonical(validate_workspace(workspace)) + b"\n"


def markdown_text(value):
    """Plain text in Markdown, including links, images, HTML and table cells."""
    value = escape(str(value), quote=True)
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", value)


def export_report(workspace, *, periods=None, context=None):
    workspace = validate_workspace(workspace)
    context = {} if context is None else context
    if (not isinstance(context, dict) or set(context) - {
            "dataset_label", "model_id", "feature_contract", "source_credit", "limitations",
            "reference_period_id"}):
        raise DataError("workspace_invalid_report_context")
    for key, value in context.items():
        if key == "limitations":
            if not isinstance(value, list) or len(value) > 30:
                raise DataError("workspace_invalid_report_context")
            for item in value:
                _text(item, 2000)
        else:
            _text(value, 2000, empty=True)
    index = {} if periods is None else {period["period_id"]: period for period in periods}
    lines = ["# Style-XⅠ scouting notes", "", "Statistical style similarity is not player ability, "
             "transfer value, guaranteed tactical fit or recruitment success. Review video and context.", ""]
    for key, label in (("dataset_label", "Dataset"), ("model_id", "Current model"),
                       ("feature_contract", "Feature contract"), ("source_credit", "Source credit")):
        if context.get(key):
            lines.extend([f"{label}: {markdown_text(context[key])}", ""])
    lines.extend(["Distances are recalculated in the app using a compatible active model. "
                  "Saved notes retain their original player-period identity.", ""])
    for shortlist in workspace["lists"]:
        lines.extend([f"## {markdown_text(shortlist['name'])}", ""])
        if not shortlist["entries"]:
            lines.extend(["No saved players.", ""])
        for entry in shortlist["entries"]:
            lines.extend([f"### {markdown_text(entry['player_name'])}", "",
                          f"{markdown_text(entry['team_name'])} · {markdown_text(entry['season_label'])}", "",
                          f"Period: {entry['period_start']} to {entry['period_end']}; "
                          f"stage: {entry['identity']['stage']}; spell: {markdown_text(entry['spell_id'])}.", "",
                          f"Saved dataset: {markdown_text(entry['dataset_id'])}; "
                          f"saved model: {markdown_text(entry['model_id'])}.", ""])
            current = index.get(entry["period_id"])
            if current is None:
                lines.extend(["This saved period is unavailable in the current dataset. Its note is retained.", ""])
            else:
                minutes, appearances = current.get("minutes"), current.get("appearances")
                if type(minutes) in (int, float) and type(appearances) is int:
                    lines.extend([f"Exposure: {markdown_text(minutes)} recorded minutes; "
                                  f"{appearances} appearances.", ""])
            lines.extend(["> " + markdown_text(line) for line in entry["note"].splitlines()]
                         if entry["note"] else ["No note saved."])
            lines.append("")
    if context.get("limitations"):
        lines.extend(["## Coverage and limitations", ""])
        lines.extend("- " + markdown_text(item) for item in context["limitations"])
        lines.append("")
    return "\n".join(lines)
