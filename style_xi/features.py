"""Source-specific feature definitions and adapters over existing profiles."""

from copy import deepcopy

from .normalize import PROFILE_IDENTITY
from .periods import make_period
from .storage import DataError


def _feature(key, family, label, definition, source_field, *, unit="actions_per_90_recorded_minutes",
             aggregation="90 * sum(count) / sum(recorded_minutes)", denominator="recorded_minutes"):
    return {"key": key, "family": family, "label": label, "definition": definition,
            "source_field": source_field, "unit": unit, "aggregation": aggregation,
            "denominator": denominator, "missing_policy": "unavailable_not_zero"}


def _statsbomb_rate(key, family, label, definition, source_field):
    return _feature(key, family, label, definition, source_field,
                    unit="actions_per_90_elapsed_minutes",
                    aggregation="90 * sum(event_count) / sum(elapsed_minutes)",
                    denominator="elapsed_minutes")


_RECENT_BASELINE = [
    _feature("passes_per_90", "circulation", "Passes", "Provider-recorded passes; restart inclusion unpublished.", "passesTotal"),
    _feature("dribbles_per_90", "take_ons", "Dribble attempts", "Provider-recorded dribble attempts; not carries.", "dribblesTotal"),
    _feature("duels_per_90", "contests", "Recorded duels", "Provider-recorded duel contests; supplier-specific definition.", "duelsTotal"),
    _feature("shots_per_90", "shooting", "Shots excluding blocks", "On-target plus off-target shots; blocked attempts excluded.", "shotsTotal"),
]
_RECENT_ENRICHED = [*_RECENT_BASELINE,
    _feature("key_passes_per_90", "creation", "Key passes", "Provider-recorded key passes; not assists or expected assists.", "passesKey"),
    _feature("interceptions_per_90", "defending", "Interceptions", "Provider-recorded interceptions; supplier-specific definition.", "interceptionsTotal"),
]

CONTRACTS = {
    "highlightly-activity-v2": _RECENT_BASELINE,
    "highlightly-enriched-v1": _RECENT_ENRICHED,
    "statsbomb-events-v1": [
        _statsbomb_rate("passes_per_90", "passing", "Passes", "All StatsBomb Pass events, including source-labelled restarts.", "type.name=Pass"),
        _feature("forward_pass_share", "passing", "Forward pass share", "Pass end x exceeds start x; unavailable if any pass lacks valid coordinates.", "Pass.location;pass.end_location", unit="fraction", aggregation="forward Pass events / all Pass events", denominator="all Pass events"),
        _statsbomb_rate("dribbles_per_90", "take_ons", "Dribble attempts", "All source-labelled Dribble events; not carries.", "type.name=Dribble"),
        _statsbomb_rate("carries_per_90", "carrying", "Carries", "All source-provided Carry events; no synthetic carry reconstruction.", "type.name=Carry"),
        _statsbomb_rate("key_passes_per_90", "chance_creation", "Shot assists", "Pass events with pass.shot_assist=true; not assists or expected assists.", "pass.shot_assist"),
        _statsbomb_rate("shots_per_90", "shooting", "Shots including blocks", "All Shot events, including blocked attempts; incompatible with Highlightly shot totals.", "type.name=Shot"),
        _statsbomb_rate("pressures_per_90", "pressure", "Pressures", "All source-labelled Pressure events; no off-ball tracking inference.", "type.name=Pressure"),
        _statsbomb_rate("interceptions_per_90", "defending", "Interceptions", "All source-labelled Interception events.", "type.name=Interception"),
    ],
}


def registry(contract="highlightly-activity-v2"):
    """Return definitions, not an assertion that a dataset passed its audit."""
    if not isinstance(contract, str) or contract not in CONTRACTS:
        raise DataError("unknown_feature_contract")
    return deepcopy(CONTRACTS[contract])


def profile_period(profile, *, period_start, period_end, position=None, spell_id="season",
                   season_label="", feature_contract="highlightly-activity-v2", person_id=None,
                   context=None):
    """Keep the existing profile metric values and completeness decisions."""
    specs = registry(feature_contract)
    if not isinstance(profile, dict):
        raise DataError("profile_period_requires_profile")
    metrics = profile.get("metrics", {})
    values = {}
    for spec in specs:
        metric = metrics.get(spec["key"], {})
        complete = metric.get("coverage", {}).get("inputs_complete") is True
        values[spec["key"]] = metric.get("value") if complete and not metric.get("reason") else None
    labels = profile.get("display_names", {})
    details = deepcopy(context or {})
    details["metrics"] = deepcopy(metrics)
    details["source_semantics"] = "recorded_counts_and_supplier_minutes; incomplete_sample"
    try:
        return make_period({k: profile[k] for k in PROFILE_IDENTITY}, period_start=period_start,
                           period_end=period_end, spell_id=spell_id,
                           player_name=" / ".join(labels.get("player", [])),
                           team_name=" / ".join(labels.get("team", [])),
                           competition_name=" / ".join(labels.get("competition", [])),
                           season_label=season_label, position=position,
                           minutes=profile["accepted_minutes"], appearances=profile["accepted_appearances"],
                           feature_contract=feature_contract, features=values,
                           source_matches=profile["contributing_match_ids"],
                           source_snapshot_ids=profile.get("source_snapshot_ids", []),
                           coverage=profile.get("coverage", {}), context=details, person_id=person_id)
    except (KeyError, TypeError):
        raise DataError("invalid_profile_period_input") from None


def audit_features(periods, contract):
    """Summarize availability and correlations without imputing source values."""
    import numpy as np
    from .periods import index_periods

    rows = list(index_periods(periods).values())
    specs = registry(contract)
    selected = [p for p in rows if p["feature_contract"] == contract]
    report = []
    for spec in specs:
        observed = [p["features"].get(spec["key"]) for p in selected]
        valid = [v for v in observed if v is not None]
        report.append({**spec, "periods": len(selected), "available": len(valid),
                       "missing": len(observed) - len(valid),
                       "minimum": min(valid) if valid else None, "maximum": max(valid) if valid else None})
    complete = [p for p in selected if all(p["features"].get(s["key"]) is not None for s in specs)]
    correlations = []
    if len(complete) >= 3:
        x = np.asarray([[p["features"][s["key"]] for s in specs] for p in complete], dtype=float)
        for i, first in enumerate(specs):
            for j, second in enumerate(specs[i + 1:], i + 1):
                value = None
                if np.std(x[:, i]) > 0 and np.std(x[:, j]) > 0:
                    value = float(np.corrcoef(x[:, i], x[:, j])[0, 1])
                correlations.append({"first": first["key"], "second": second["key"], "pearson": value})
    return {"feature_contract": contract, "features": report, "complete_periods": len(complete),
            "correlations": correlations,
            "interpretation": "Availability and correlation do not establish source accuracy or scouting validity."}
