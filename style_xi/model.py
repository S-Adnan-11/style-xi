"""Frozen numerical style models, exact retrieval and descriptive K-Means groups.

Training is an operator operation. Inference reconstructs arithmetic from validated
JSON values and never deserializes executable Python objects.
"""

from collections import Counter
from copy import deepcopy
import math
import platform

import numpy as np

from .features import registry
from .periods import (OUTFIELD_POSITIONS, compatible_period, index_periods, normalized_search,
                      scope_key, validate_period)
from .storage import DataError, canonical, digest

MODEL_KEYS = {
    "schema_version", "kind", "model_id", "transform_hash", "feature_contract", "feature_specs",
    "feature_order", "active_features", "dropped_features", "scaling", "distance", "center", "scale",
    "weights", "training", "inference_scopes", "eligibility", "clusters", "projection", "seed",
    "metadata", "versions",
}
_TRANSFORM_KEYS = ("feature_contract", "feature_specs", "feature_order", "active_features",
                   "dropped_features", "scaling", "distance", "center", "scale", "weights")
MIXED_OUTFIELD_LABEL = "Outfield (mixed observations)"


def _finite(value, *, nonnegative=False):
    return type(value) in (int, float) and math.isfinite(value) and (not nonnegative or value >= 0)


def _vector(value, length):
    return isinstance(value, list) and len(value) == length and all(_finite(v) for v in value)


def _hashes(model):
    model["transform_hash"] = digest({k: model[k] for k in _TRANSFORM_KEYS})
    model["model_id"] = digest({k: v for k, v in model.items() if k != "model_id"})
    return model


def _settings(min_minutes, min_appearances, eligible_positions=None):
    if (not _finite(min_minutes, nonnegative=True) or min_minutes > 1e7
            or type(min_appearances) is not int or not 1 <= min_appearances <= 10000):
        raise DataError("invalid_model_exposure_policy")
    positions = list(OUTFIELD_POSITIONS) if eligible_positions is None else eligible_positions
    allowed = (*OUTFIELD_POSITIONS, MIXED_OUTFIELD_LABEL)
    if (not isinstance(positions, (list, tuple)) or not positions
            or any(not isinstance(p, str) or p not in allowed for p in positions)
            or len(set(positions)) != len(positions)):
        raise DataError("invalid_model_observed_position_policy")
    return {"min_minutes": min_minutes, "min_appearances": min_appearances,
            "positions": list(positions)}


def eligibility(model, period):
    """Return all applicable reasons. Missing features never become zero."""
    validate_period(period)
    return _eligibility(model, period)


def _eligibility(model, period):
    reasons = []
    if (period["feature_contract"] != model["feature_contract"]
            or scope_key(period) not in model["inference_scopes"]):
        reasons.append("incompatible_model_scope")
    settings = model["eligibility"]
    if period["minutes"] < settings["min_minutes"]:
        reasons.append("below_min_minutes")
    if period["appearances"] < settings["min_appearances"]:
        reasons.append("below_min_appearances")
    if period["position"] not in settings["positions"]:
        reasons.append("unsupported_observed_position")
    for key in model["feature_order"]:
        if period["features"].get(key) is None:
            reasons.append("missing_feature:" + key)
    for spec in model["feature_specs"]:
        value = period["features"].get(spec["key"])
        if value is not None and spec["unit"] == "fraction" and not 0 <= value <= 1:
            reasons.append("invalid_feature_range:" + spec["key"])
    return reasons


def _validate_model(model):
    """Check schema and numeric consistency; callers still need external trust."""
    if (not isinstance(model, dict) or set(model) != MODEL_KEYS
            or type(model.get("schema_version")) is not int or model["schema_version"] != 1
            or model.get("kind") != "frozen_style_model"):
        raise DataError("unsupported_style_model_schema")
    specs = registry(model["feature_contract"])
    by_key = {s["key"]: s for s in specs}
    keys = model["feature_order"]
    if (not isinstance(keys, list) or not 2 <= len(keys) <= 64
            or any(not isinstance(k, str) or k not in by_key for k in keys)
            or len(keys) != len(set(keys)) or model["feature_specs"] != [by_key[k] for k in keys]):
        raise DataError("invalid_model_feature_order")
    n = len(keys)
    for field in ("center", "scale", "weights"):
        if not _vector(model[field], n):
            raise DataError("invalid_model_numeric_state")
    if (any(s <= 0 for s in model["scale"]) or any(w < 0 for w in model["weights"])
            or not math.isclose(math.fsum(model["weights"]), 1.0, rel_tol=0, abs_tol=1e-12)):
        raise DataError("invalid_model_scales_or_weights")
    active, dropped = model["active_features"], model["dropped_features"]
    if (not isinstance(active, list) or not isinstance(dropped, list)
            or active != [k for k, w in zip(keys, model["weights"]) if w > 0]
            or dropped != [k for k, w in zip(keys, model["weights"]) if w == 0]
            or len(active) < 2):
        raise DataError("invalid_model_active_features")
    if model["scaling"] not in ("standard", "robust") or model["distance"] != "weighted_euclidean":
        raise DataError("unsupported_style_model_transform")
    settings = model["eligibility"]
    if (not isinstance(settings, dict) or set(settings) != {"min_minutes", "min_appearances", "positions"}
            or _settings(settings.get("min_minutes"), settings.get("min_appearances"), settings.get("positions")) != settings):
        raise DataError("invalid_model_exposure_policy")
    scopes = model["inference_scopes"]
    if not isinstance(scopes, list) or not 1 <= len(scopes) <= 1000:
        raise DataError("invalid_model_inference_scopes")
    for scope in scopes:
        if (not isinstance(scope, dict)
                or set(scope) != {"provider", "competition_id", "season", "stage", "feature_contract"}
                or not isinstance(scope["provider"], str) or not scope["provider"]
                or type(scope["competition_id"]) is not int or scope["competition_id"] <= 0
                or type(scope["season"]) is not int or scope["stage"] not in ("regular", "playoff")
                or scope["feature_contract"] != model["feature_contract"]):
            raise DataError("invalid_model_inference_scopes")
    if len({canonical(s) for s in scopes}) != len(scopes):
        raise DataError("duplicate_model_inference_scope")
    training = model["training"]
    if (not isinstance(training, dict)
            or set(training) != {"period_ids", "periods_sha256", "person_count", "rows"}
            or not isinstance(training["period_ids"], list)
            or training["period_ids"] != sorted(set(training["period_ids"]))
            or any(not isinstance(k, str) or len(k) != 64 for k in training["period_ids"])
            or training["rows"] != len(training["period_ids"]) or training["rows"] < 3
            or type(training["person_count"]) is not int or not 1 <= training["person_count"] <= training["rows"]
            or not isinstance(training["periods_sha256"], str) or len(training["periods_sha256"]) != 64):
        raise DataError("invalid_model_training_manifest")
    if type(model["seed"]) is not int or not 0 <= model["seed"] < 2**31:
        raise DataError("invalid_model_seed")
    clusters = model["clusters"]
    if (not isinstance(clusters, dict)
            or set(clusters) != {"available", "reason", "k", "centers", "diagnostics", "policy"}
            or type(clusters["available"]) is not bool or not isinstance(clusters["diagnostics"], list)
            or len(clusters["diagnostics"]) > 11 or not isinstance(clusters["policy"], dict)):
        raise DataError("invalid_model_cluster_state")
    if clusters["available"]:
        if (type(clusters["k"]) is not int or not 2 <= clusters["k"] <= 12
                or not isinstance(clusters["centers"], list) or len(clusters["centers"]) != clusters["k"]
                or any(not _vector(row, n) for row in clusters["centers"])
                or clusters["reason"] is not None):
            raise DataError("invalid_model_cluster_centers")
    elif clusters["centers"] != [] or clusters["k"] is not None or not isinstance(clusters["reason"], str):
        raise DataError("invalid_unavailable_cluster_state")
    projection = model["projection"]
    if (not isinstance(projection, dict)
            or set(projection) != {"center", "components", "explained_variance_ratio", "label"}
            or not _vector(projection["center"], n)
            or not isinstance(projection["components"], list) or len(projection["components"]) != 2
            or any(not _vector(row, n) for row in projection["components"])
            or not _vector(projection["explained_variance_ratio"], 2)
            or any(not 0 <= v <= 1 for v in projection["explained_variance_ratio"])
            or projection["label"] != "Training-fitted PCA projection; ranks use the full feature space."):
        raise DataError("invalid_model_projection")
    if not isinstance(model["metadata"], dict) or not isinstance(model["versions"], dict):
        raise DataError("invalid_model_metadata")
    try:
        expected_transform = digest({k: model[k] for k in _TRANSFORM_KEYS})
        expected_id = digest({k: v for k, v in model.items() if k != "model_id"})
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise DataError("invalid_model_json_values") from None
    if model["transform_hash"] != expected_transform or model["model_id"] != expected_id:
        raise DataError("style_model_digest_mismatch")
    return model


def validate_model(model):
    try:
        return _validate_model(model)
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError, UnicodeError):
        raise DataError("malformed_style_model") from None


def _transform(model, period):
    if _eligibility(model, period):
        raise DataError("player_period_ineligible_for_model")
    values = np.asarray([period["features"][k] for k in model["feature_order"]], dtype=float)
    out = (values - np.asarray(model["center"])) / np.asarray(model["scale"]) * np.sqrt(model["weights"])
    if not np.all(np.isfinite(out)):
        raise DataError("nonfinite_style_transform")
    return out


def transform(model, period):
    validate_model(model)
    validate_period(period)
    return _transform(model, period).tolist()


def _cluster_diagnostics(x, *, k_values, seed, min_size, min_silhouette, min_stability,
                         min_fraction, max_fraction, min_training_samples, selection_tolerance, n_init):
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score, silhouette_score
    from threadpoolctl import threadpool_limits

    minimum_size = max(min_size, math.ceil(min_fraction * len(x)))
    policy = {"candidate_k": list(k_values), "min_size": min_size,
              "min_fraction": min_fraction, "effective_min_size": minimum_size,
              "max_fraction": max_fraction, "min_training_samples": min_training_samples,
              "n_init": n_init, "selection_tolerance": selection_tolerance,
              "min_silhouette": min_silhouette,
              "min_stability": min_stability, "silhouette_sample_limit": 1000,
              "seed_repeats": 3, "resample_fraction": 0.8,
              "selection": "highest passing silhouette; smaller K within selection tolerance"}
    diagnostics, candidates = [], []
    n = len(x)
    unique_count = len(np.unique(x, axis=0))
    with threadpool_limits(limits=1):
        for k in k_values:
            if n < max(min_training_samples, 5 * k, k + 1, k * minimum_size):
                diagnostics.append({"k": k, "accepted": False, "reasons": ["insufficient_training_population"]})
                continue
            if unique_count < k:
                diagnostics.append({"k": k, "accepted": False, "reasons": ["undersized_or_degenerate_cluster"]})
                continue
            fitted = KMeans(n_clusters=k, n_init=n_init, random_state=seed, algorithm="lloyd").fit(x)
            labels = fitted.labels_
            counts = np.bincount(labels, minlength=k)
            reasons = []
            if len(np.unique(labels)) != k or min(counts) < minimum_size:
                reasons.append("undersized_or_degenerate_cluster")
            if max(counts) / n > max_fraction:
                reasons.append("dominant_cluster")
            silhouette = None
            if 1 < len(np.unique(labels)) < n:
                silhouette = float(silhouette_score(x, labels, sample_size=min(n, 1000), random_state=seed))
            if silhouette is None or silhouette < min_silhouette:
                reasons.append("insufficient_separation")
            seed_scores, resample_scores = [], []
            for offset in (1, 2):
                other = KMeans(n_clusters=k, n_init=n_init, random_state=seed + offset).fit(x)
                seed_scores.append(float(adjusted_rand_score(labels, other.labels_)))
            rng = np.random.default_rng(seed + 3)
            for offset in range(2):
                subset = rng.choice(n, max(k, int(n * 0.8)), replace=False)
                other = KMeans(n_clusters=k, n_init=n_init, random_state=seed + 3 + offset).fit(x[subset])
                resample_scores.append(float(adjusted_rand_score(labels, other.predict(x))))
            stability = min(seed_scores + resample_scores)
            if stability < min_stability:
                reasons.append("insufficient_seed_or_resample_stability")
            diagnostic = {"k": k, "accepted": not reasons, "reasons": reasons,
                          "silhouette": silhouette, "sizes": counts.tolist(),
                          "seed_ari": seed_scores, "resample_ari": resample_scores,
                          "minimum_stability_ari": stability, "inertia": float(fitted.inertia_)}
            diagnostics.append(diagnostic)
            if not reasons:
                centers = sorted(fitted.cluster_centers_.tolist())
                candidates.append((silhouette, -k, centers))
    if not candidates:
        return {"available": False, "reason": "no_candidate_passed_cluster_policy", "k": None,
                "centers": [], "diagnostics": diagnostics, "policy": policy}
    highest = max(c[0] for c in candidates)
    _, negative_k, centers = max((c for c in candidates if highest - c[0] <= selection_tolerance),
                                 key=lambda v: v[1])
    return {"available": True, "reason": None, "k": -negative_k, "centers": centers,
            "diagnostics": diagnostics, "policy": policy}


def train_model(periods, *, training_ids, feature_keys=None, scaling="standard", seed=41,
                k_values=(2, 3, 4, 5, 6, 7, 8), cluster_min_size=5, min_silhouette=0.08,
                min_stability=0.6, min_minutes=180, min_appearances=3, metadata=None,
                min_cluster_fraction=0.02, max_cluster_fraction=0.8,
                min_cluster_training_samples=40, cluster_selection_tolerance=0.01, n_init=20,
                eligible_positions=None):
    """Fit only the explicit training IDs. Other catalog rows define supported scopes."""
    index = index_periods(periods)
    if (not isinstance(training_ids, (list, tuple)) or len(training_ids) < 3
            or any(not isinstance(k, str) or k not in index for k in training_ids)
            or len(set(training_ids)) != len(training_ids)):
        raise DataError("model_requires_unique_explicit_training_ids")
    training = [index[k] for k in sorted(training_ids)]
    contracts = {p["feature_contract"] for p in training}
    if len(contracts) != 1:
        raise DataError("training_requires_one_feature_contract")
    contract = next(iter(contracts))
    specs = registry(contract)
    if feature_keys is not None:
        if (not isinstance(feature_keys, (list, tuple)) or len(set(feature_keys)) != len(feature_keys)
                or any(k not in {s["key"] for s in specs} for k in feature_keys)):
            raise DataError("invalid_training_feature_selection")
        by_key = {s["key"]: s for s in specs}
        specs = [by_key[k] for k in feature_keys]
    if len(specs) < 2:
        raise DataError("model_requires_two_varying_features")
    if scaling not in ("standard", "robust"):
        raise DataError("unsupported_training_scaling")
    if type(seed) is not int or not 0 <= seed < 2**31 - 32:
        raise DataError("invalid_model_seed")
    if (not isinstance(k_values, (list, tuple)) or not 1 <= len(k_values) <= 11
            or any(type(k) is not int or not 2 <= k <= 12 for k in k_values)
            or len(set(k_values)) != len(k_values) or type(cluster_min_size) is not int
            or not 2 <= cluster_min_size <= 10000
            or not _finite(min_silhouette) or not -1 <= min_silhouette <= 1
            or not _finite(min_stability) or not 0 <= min_stability <= 1
            or not _finite(min_cluster_fraction) or not 0 <= min_cluster_fraction <= 0.5
            or not _finite(max_cluster_fraction) or not 0.5 <= max_cluster_fraction <= 1
            or type(min_cluster_training_samples) is not int or not 3 <= min_cluster_training_samples <= 100000
            or not _finite(cluster_selection_tolerance) or not 0 <= cluster_selection_tolerance <= 0.1
            or type(n_init) is not int or not 1 <= n_init <= 100):
        raise DataError("invalid_cluster_selection_policy")
    keys = [s["key"] for s in specs]
    scopes = sorted({canonical(scope_key(p)): scope_key(p) for p in periods
                     if p["feature_contract"] == contract}.values(), key=canonical)
    model = {"feature_contract": contract, "feature_order": keys, "feature_specs": specs,
             "inference_scopes": scopes, "eligibility": _settings(min_minutes, min_appearances, eligible_positions)}
    if any(_eligibility(model, p) for p in training):
        raise DataError("training_contains_ineligible_player_period")
    source_use = set()
    for period in training:
        for mid in period["source_matches"]:
            key = (period["identity"]["provider"], period["person_id"], mid)
            if key in source_use:
                raise DataError("training_periods_repeat_person_match_exposure")
            source_use.add(key)
    x = np.asarray([[p["features"][key] for key in keys] for p in training], dtype=float)
    if scaling == "standard":
        center = np.mean(x, axis=0)
        scale = np.std(x, axis=0, ddof=0)
    else:
        center = np.median(x, axis=0)
        scale = np.percentile(x, 75, axis=0) - np.percentile(x, 25, axis=0)
    active = scale > np.maximum(1.0, np.max(np.abs(x), axis=0)) * 1e-12
    if int(sum(active)) < 2:
        raise DataError("model_requires_two_varying_features")
    scale = np.where(active, scale, 1.0)
    families = Counter(s["family"] for s, yes in zip(specs, active) if yes)
    weights = np.asarray([1 / len(families) / families[s["family"]] if yes else 0
                          for s, yes in zip(specs, active)], dtype=float)
    transformed = (x - center) / scale * np.sqrt(weights)
    if not np.all(np.isfinite(transformed)):
        raise DataError("nonfinite_training_transform")
    clusters = _cluster_diagnostics(transformed, k_values=tuple(sorted(k_values)), seed=seed,
                                    min_size=cluster_min_size, min_silhouette=min_silhouette,
                                    min_stability=min_stability, min_fraction=min_cluster_fraction,
                                    max_fraction=max_cluster_fraction,
                                    min_training_samples=min_cluster_training_samples,
                                    selection_tolerance=cluster_selection_tolerance, n_init=n_init)
    from sklearn.decomposition import PCA
    from importlib.metadata import version
    from threadpoolctl import threadpool_limits

    with threadpool_limits(limits=1):
        pca = PCA(n_components=2, svd_solver="full").fit(transformed)
    model.update({
        "schema_version": 1, "kind": "frozen_style_model", "feature_specs": specs,
        "active_features": [k for k, yes in zip(keys, active) if yes],
        "dropped_features": [k for k, yes in zip(keys, active) if not yes],
        "scaling": scaling, "distance": "weighted_euclidean", "center": center.tolist(),
        "scale": scale.tolist(), "weights": weights.tolist(), "seed": seed,
        "training": {"period_ids": sorted(training_ids), "periods_sha256": digest(training),
                     "person_count": len({p["person_id"] for p in training}), "rows": len(training)},
        "clusters": clusters,
        "projection": {"center": pca.mean_.tolist(), "components": pca.components_.tolist(),
                       "explained_variance_ratio": pca.explained_variance_ratio_.tolist(),
                       "label": "Training-fitted PCA projection; ranks use the full feature space."},
        "metadata": deepcopy(metadata or {}),
        "versions": {"python": platform.python_version(), "numpy": version("numpy"),
                     "scikit-learn": version("scikit-learn"), "implementation": "style-model-v1"},
    })
    return validate_model(_hashes(model))


def _pair(model, query, candidate):
    q, c = _transform(model, query), _transform(model, candidate)
    parts = []
    for i, spec in enumerate(model["feature_specs"]):
        key = spec["key"]
        delta = candidate["features"][key] - query["features"][key]
        contribution = float((c[i] - q[i]) ** 2)
        parts.append({"key": key, "label": spec["label"], "family": spec["family"], "unit": spec["unit"],
                      "reference": query["features"][key], "candidate": candidate["features"][key],
                      "raw_delta": delta, "scale": model["scale"][i], "weight": model["weights"][i],
                      "standardized_delta": delta / model["scale"][i] if model["weights"][i] else None,
                      "squared_distance_contribution": contribution})
    squared = math.fsum(p["squared_distance_contribution"] for p in parts)
    if not math.isfinite(squared):
        raise DataError("nonfinite_style_distance")
    return {"reference_id": query["period_id"], "candidate_id": candidate["period_id"],
            "model_id": model["model_id"], "transform_hash": model["transform_hash"],
            "distance": math.sqrt(squared), "distance_squared": squared, "features": parts,
            "largest_differences": [p["key"] for p in sorted(parts, key=lambda p: (-p["squared_distance_contribution"], p["key"]))[:3]],
            "closest_features": [p["key"] for p in sorted(parts, key=lambda p: (p["squared_distance_contribution"], p["key"]))[:3]]}


def explain_pair(model, query, candidate):
    validate_model(model)
    validate_period(query)
    validate_period(candidate)
    return _pair(model, query, candidate)


def _predict_cluster(model, period):
    if not model["clusters"]["available"]:
        return None
    vector = _transform(model, period)
    centers = np.asarray(model["clusters"]["centers"])
    return int(np.argmin(np.sum((centers - vector) ** 2, axis=1)))


def predict_cluster(model, period):
    validate_model(model)
    validate_period(period)
    if _eligibility(model, period):
        return None
    return _predict_cluster(model, period)


def project_period(model, period):
    validate_model(model)
    validate_period(period)
    vector = _transform(model, period)
    pca = model["projection"]
    return ((vector - np.asarray(pca["center"])) @ np.asarray(pca["components"]).T).tolist()


def _filters(filters):
    filters = filters or {}
    allowed = {"seasons", "competitions", "positions", "providers", "min_minutes", "min_appearances",
               "max_age", "min_age", "search", "cluster", "period_ids"}
    if not isinstance(filters, dict) or set(filters) - allowed:
        raise DataError("unsupported_candidate_filter")
    for key in ("seasons", "competitions", "positions", "providers", "period_ids"):
        if key in filters and (not isinstance(filters[key], (list, tuple)) or len(filters[key]) > 10000):
            raise DataError("invalid_candidate_filter")
    for key in ("min_minutes", "min_appearances", "max_age", "min_age"):
        if key in filters and not _finite(filters[key], nonnegative=True):
            raise DataError("invalid_numeric_candidate_filter")
    if "search" in filters:
        normalized_search(filters["search"])
    if "cluster" in filters and (type(filters["cluster"]) is not int or not 0 <= filters["cluster"] < 12):
        raise DataError("invalid_candidate_cluster_filter")
    return filters


def _matches_filters(model, period, filters):
    for field, value in (("seasons", period["identity"]["season"]),
                         ("competitions", period["identity"]["competition_id"]),
                         ("providers", period["identity"]["provider"]),
                         ("positions", period["position"]), ("period_ids", period["period_id"])):
        if field in filters and value not in filters[field]:
            return False
    if period["minutes"] < filters.get("min_minutes", 0) or period["appearances"] < filters.get("min_appearances", 0):
        return False
    if "max_age" in filters or "min_age" in filters:
        context = period["context"]
        age = context.get("age")
        if (context.get("age_verified") is not True or not _finite(age, nonnegative=True)
                or not filters.get("min_age", 0) <= age <= filters.get("max_age", 150)):
            return False
    terms = normalized_search(filters.get("search", "")).split()
    labels = normalized_search(period["player_name"] + " " + period["team_name"])
    if not all(term in labels for term in terms):
        return False
    if "cluster" in filters and _predict_cluster(model, period) != filters["cluster"]:
        return False
    return True


def retrieve(model, periods, query_id, *, filters=None, limit=20):
    """Rank all eligible people across clusters; filters never refit the model."""
    validate_model(model)
    index = index_periods(periods)
    filters = _filters(filters)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise DataError("retrieval_limit_requires_integer_1_to_100")
    if not isinstance(query_id, str) or query_id not in index:
        raise DataError("reference_player_period_not_found")
    query = index[query_id]
    reference_reasons = _eligibility(model, query)
    result = {"model_id": model["model_id"], "reference_id": query_id,
              "matches": [], "excluded": [], "eligible_count": 0, "filtered_count": 0,
              "reference_reasons": reference_reasons, "filters": deepcopy(filters)}
    if reference_reasons:
        return result
    candidates = []
    for period in index.values():
        reasons = _eligibility(model, period)
        # Provider ID remains a second guard if a crosswalk is incomplete or contradictory.
        if (period["person_id"] == query["person_id"]
                or (period["identity"]["provider"], period["identity"]["player_id"])
                == (query["identity"]["provider"], query["identity"]["player_id"])):
            reasons.append("same_person")
        if reasons:
            result["excluded"].append({"period_id": period["period_id"], "reasons": reasons})
            continue
        result["eligible_count"] += 1
        if not _matches_filters(model, period, filters):
            continue
        result["filtered_count"] += 1
        candidates.append(period)
    ranked = []
    if candidates:
        x = np.asarray([[p["features"][k] for k in model["feature_order"]] for p in candidates], dtype=float)
        vectors = (x - np.asarray(model["center"])) / np.asarray(model["scale"]) * np.sqrt(model["weights"])
        deltas = vectors - _transform(model, query)
        if not np.all(np.isfinite(deltas)):
            raise DataError("nonfinite_style_distance")
        ranked = sorted((math.fsum(float(v) ** 2 for v in delta), p["period_id"])
                        for p, delta in zip(candidates, deltas))
    counts = Counter(squared for squared, _ in ranked)
    prior, rank = None, 0
    for position, (squared, candidate_id) in enumerate(ranked[:limit], 1):
        if prior is None or squared != prior:
            rank = position
        pair = _pair(model, query, index[candidate_id])
        pair["rank"] = rank
        pair["tie_size"] = counts[squared]
        result["matches"].append(pair)
        prior = squared
    result["excluded"].sort(key=lambda row: row["period_id"])
    return result


def cluster_groups(model, periods):
    """Describe centroid tendencies and nearest representatives; no tactical roles."""
    validate_model(model)
    index = index_periods(periods)
    clusters = model["clusters"]
    if not clusters["available"]:
        return {"available": False, "reason": clusters["reason"], "groups": []}
    groups = []
    for label, center in enumerate(clusters["centers"]):
        signatures = []
        for i, spec in enumerate(model["feature_specs"]):
            z = center[i] / math.sqrt(model["weights"][i]) if model["weights"][i] else 0.0
            signatures.append({"key": spec["key"], "label": spec["label"], "unit": spec["unit"],
                               "standardized_tendency": z,
                               "centroid_value": model["center"][i] + z * model["scale"][i],
                               "direction": "higher" if z > 0 else "lower" if z < 0 else "average"})
        prominent = sorted(signatures, key=lambda s: (-abs(s["standardized_tendency"]), s["key"]))[:2]
        name = " · ".join(f"{s['direction'].capitalize()} {s['label'].lower()}" for s in prominent)
        members = []
        for period in index.values():
            if _eligibility(model, period) or _predict_cluster(model, period) != label:
                continue
            vector = _transform(model, period)
            members.append((float(np.sum((vector - np.asarray(center)) ** 2)), period["period_id"]))
        members.sort()
        groups.append({"cluster": label, "name": name, "signatures": signatures,
                       "members": [pid for _, pid in members], "size": len(members),
                       "representatives": [pid for _, pid in members[:3]]})
    return {"available": True, "reason": None, "groups": groups,
            "meaning": "Measured activity tendencies; groups are not inferred tactical roles."}
