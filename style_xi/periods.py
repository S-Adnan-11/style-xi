"""Explicit player-period identities and accent-insensitive catalog search."""

from copy import deepcopy
from datetime import date
import math
import re
import unicodedata

from .normalize import PROFILE_IDENTITY
from .similarity import identity as profile_identity
from .storage import DataError, canonical, digest

OUTFIELD_POSITIONS = ("Defender", "Midfielder", "Forward")
PERIOD_KEYS = {
    "schema_version", "period_id", "identity", "period_start", "period_end", "spell_id",
    "person_id", "player_name", "team_name", "competition_name", "season_label", "position",
    "minutes", "appearances", "feature_contract", "features", "source_matches",
    "source_snapshot_ids", "coverage", "context",
}


def _text(value, *, maximum=240, empty=False):
    if (not isinstance(value, str) or len(value) > maximum or (not value and not empty)
            or any(unicodedata.category(c) in ("Cc", "Cs") for c in value)):
        raise DataError("invalid_period_text")
    return value


def _date(value):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise DataError("period_requires_iso_calendar_dates") from None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1e12


def period_key(identity, period_start, period_end, spell_id):
    """Names are display labels; changing a label cannot change this identifier."""
    return digest({"identity": identity, "period_start": period_start,
                   "period_end": period_end, "spell_id": spell_id})


def _validate_period(period):
    """Validate one derived period. This does not grant data or model approval."""
    if (not isinstance(period, dict) or set(period) != PERIOD_KEYS
            or type(period.get("schema_version")) is not int or period["schema_version"] != 1):
        raise DataError("unsupported_player_period_schema")
    profile_identity(period["identity"])
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", period["identity"]["provider"]):
        raise DataError("invalid_period_provider")
    start, end = _date(period["period_start"]), _date(period["period_end"])
    if start > end:
        raise DataError("period_end_precedes_start")
    _text(period["spell_id"], maximum=100)
    if period["period_id"] != period_key(period["identity"], start, end, period["spell_id"]):
        raise DataError("player_period_identity_digest_mismatch")
    _text(period["person_id"], maximum=128)
    for key in ("player_name", "team_name", "competition_name", "season_label"):
        _text(period[key], empty=True)
    if period["position"] is not None:
        _text(period["position"], maximum=80)
    if (not _number(period["minutes"]) or type(period["appearances"]) is not int
            or not 0 <= period["appearances"] <= 100000):
        raise DataError("invalid_period_exposure")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", period["feature_contract"]):
        raise DataError("invalid_feature_contract_identifier")
    values = period["features"]
    if not isinstance(values, dict) or not 1 <= len(values) <= 64:
        raise DataError("invalid_period_features")
    for key, value in values.items():
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", key)
                or value is not None and not _number(value)):
            raise DataError("invalid_period_feature_value")
    matches = period["source_matches"]
    if (not isinstance(matches, list) or len(matches) > 10000
            or any(type(mid) is not int or mid <= 0 for mid in matches)
            or matches != sorted(set(matches)) or len(matches) != period["appearances"]):
        raise DataError("invalid_period_source_matches")
    snapshots = period["source_snapshot_ids"]
    if (not isinstance(snapshots, list) or len(snapshots) > 20000
            or any(not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", s)
                   for s in snapshots) or snapshots != sorted(set(snapshots))):
        raise DataError("invalid_period_source_snapshots")
    if not isinstance(period["coverage"], dict) or not isinstance(period["context"], dict):
        raise DataError("invalid_period_context")
    try:
        canonical(period)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise DataError("invalid_period_json_values") from None
    return period


def validate_period(period):
    try:
        return _validate_period(period)
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError, UnicodeError):
        raise DataError("malformed_player_period") from None


def make_period(identity, *, period_start, period_end, spell_id="season", player_name="",
                team_name="", competition_name="", season_label="", position=None, minutes,
                appearances, feature_contract, features, source_matches, source_snapshot_ids=(),
                coverage=None, context=None, person_id=None):
    """Create a period from audited aggregates; no date or spell is inferred."""
    profile_identity(identity)
    value = {
        "schema_version": 1,
        "period_id": period_key(identity, period_start, period_end, spell_id),
        "identity": deepcopy(identity), "period_start": period_start, "period_end": period_end,
        "spell_id": spell_id, "person_id": person_id or f"{identity['provider']}:{identity['player_id']}",
        "player_name": player_name, "team_name": team_name, "competition_name": competition_name,
        "season_label": season_label, "position": position, "minutes": minutes,
        "appearances": appearances, "feature_contract": feature_contract,
        "features": deepcopy(features), "source_matches": sorted(source_matches),
        "source_snapshot_ids": sorted(source_snapshot_ids),
        "coverage": deepcopy(coverage or {}), "context": deepcopy(context or {}),
    }
    return validate_period(value)


def index_periods(periods):
    if not isinstance(periods, list) or len(periods) > 100000:
        raise DataError("period_catalog_requires_bounded_list")
    result = {}
    for period in periods:
        validate_period(period)
        if period["period_id"] in result:
            raise DataError("duplicate_player_period")
        result[period["period_id"]] = period
    return result


def normalized_search(value):
    """Normalize accents without changing the displayed name or identity."""
    if not isinstance(value, str) or len(value) > 500:
        raise DataError("search_requires_bounded_text")
    # These Latin letters do not decompose under NFKD. Aliases affect lookup only.
    aliases = str.maketrans({"ø": "o", "ł": "l", "æ": "ae", "œ": "oe",
                             "đ": "d", "ð": "d", "þ": "th"})
    folded = unicodedata.normalize("NFKD", value).casefold().translate(aliases)
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


def search_periods(periods, query="", *, seasons=None, competitions=None, positions=None):
    index = index_periods(periods)
    terms = normalized_search(query).split()
    found = []
    for period in index.values():
        if seasons is not None and period["identity"]["season"] not in seasons:
            continue
        if competitions is not None and period["identity"]["competition_id"] not in competitions:
            continue
        if positions is not None and period["position"] not in positions:
            continue
        haystack = normalized_search(" ".join(period[k] for k in
                                     ("player_name", "team_name", "competition_name", "season_label")))
        if all(term in haystack for term in terms):
            found.append(period)
    return sorted(found, key=lambda p: (normalized_search(p["player_name"]),
                                       p["period_start"], p["team_name"], p["period_id"]))


def available_seasons(periods, year=None):
    """A bare year returns choices; it never silently chooses one season."""
    index = index_periods(periods)
    if year is not None and (type(year) is not int or not 1800 <= year <= 2300):
        raise DataError("season_year_requires_four_digit_integer")
    choices = {}
    for period in index.values():
        if year is not None and not int(period["period_start"][:4]) <= year <= int(period["period_end"][:4]):
            continue
        key = (period["identity"]["provider"], period["identity"]["season"], period["season_label"])
        choices[key] = {"provider": key[0], "season": key[1], "season_label": key[2]}
    return [choices[k] for k in sorted(choices)]


def scope_key(period):
    return {**{k: period["identity"][k] for k in ("provider", "competition_id", "season", "stage")},
            "feature_contract": period["feature_contract"]}


def compatible_period(model, period):
    validate_period(period)
    return (period["feature_contract"] == model.get("feature_contract")
            and scope_key(period) in model.get("inference_scopes", []))
