"""Football scouting over precomputed, operator-approved numeric artifacts."""

import base64
from collections import Counter
from datetime import date
from html import escape
import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from . import workspace as ws
from .artifacts import ArtifactStore
from .assets import initials, load_portrait
from .demo import load_demo
from .model import (cluster_groups, eligibility, explain_pair, predict_cluster,
                    project_period, retrieve)
from .periods import index_periods, search_periods
from .storage import DataError, digest

PAGES = ("Find a match", "Style groups", "Compare", "Shortlists", "Model & data")


@st.cache_data(show_spinner=False, max_entries=1)
def demo_bundle():
    return load_demo()


@st.cache_data(show_spinner=False, max_entries=4, ttl=600)
def registered_bundle(trust_file, trust_sha, artifact_id, content_sha):
    return ArtifactStore(trust_file, trust_sha).load(artifact_id)


def _operator():
    path, sha = os.environ.get("STYLE_XI_TRUST_FILE"), os.environ.get("STYLE_XI_TRUST_SHA256")
    if not path and not sha:
        return None, None
    if not path or not sha:
        raise DataError("operator_registration_incomplete")
    store = ArtifactStore(path, sha)
    return store, store.trust()


def _period_label(period):
    return (f"{period['player_name']} · {period['team_name']} · {period['season_label']}"
            f" · {period['period_start']} to {period['period_end']}")


def _html(value):
    return escape(str(value), quote=True)


def _md(value):
    return ws.markdown_text(value)


def _heading(value):
    st.html(f"<h2>{_html(value)}</h2>")


def _exposure_word(period):
    return "elapsed" if period["feature_contract"] == "statsbomb-events-v1" else "recorded"


def _unit(value):
    return {"actions_per_90_recorded_minutes": "per 90 recorded minutes",
            "actions_per_90_elapsed_minutes": "per 90 elapsed minutes",
            "actions_per_90_minutes": "per 90 minutes", "fraction": "share (0–1)"}.get(value, value.replace("_", " "))


def _control_key(name):
    epoch = st.session_state.get("sx_widget_epoch", 0)
    return name if epoch == 0 else f"{name}_{epoch}"


def _choices_key(name, choices):
    signature = digest(list(choices))
    prior = st.session_state.get(name + "_choices")
    revision = st.session_state.get(name + "_revision", 0)
    if prior is not None and prior != signature:
        revision += 1
    st.session_state[name + "_choices"] = signature
    st.session_state[name + "_revision"] = revision
    base = _control_key(name)
    return base if revision == 0 else f"{base}_r{revision}"


def _initial_reference(found, model):
    eligible = [period for period in found if not eligibility(model, period)]
    pool = eligible or found
    person = pool[0]["person_id"]
    return max((period for period in pool if period["person_id"] == person),
               key=lambda period: ((date.fromisoformat(period["period_end"]) -
                                    date.fromisoformat(period["period_start"])).days,
                                   period["minutes"]))["period_id"]


def _style(appearance):
    folder = Path(__file__).parent
    font = base64.b64encode((folder / "static/BarlowCondensed-SemiBold.ttf").read_bytes()).decode()
    css = (folder / "scout.css").read_text("utf-8")
    dark = ":root {--sx-ground:#101b2c;--sx-surface:#192940;--sx-ink:#edf3fb;--sx-muted:#bac9dc;--sx-rule:#4d627e;--sx-accent:#ffa28c;--sx-wash:#304560;--sx-focus:#9dc8ff}"
    if appearance == "Dark":
        css += dark
    elif appearance == "System":
        css += "@media(prefers-color-scheme:dark){" + dark + "}"
    st.html("<style>@font-face{font-family:'Barlow Condensed';font-weight:600;"
            f"font-display:swap;src:url(data:font/ttf;base64,{font}) format('truetype');}}" + css + "</style>")


def _portrait(period, bundle, asset_root):
    entry = next((a for a in bundle["assets"] if a["person_id"] == period["person_id"]), None)
    raw = load_portrait(asset_root, entry, period["person_id"]) if entry and asset_root else None
    if raw:
        mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[entry["format"]]
        encoded = base64.b64encode(raw).decode("ascii")
        crop = entry.get("display_crop")
        if crop:
            factor = max(88 / (entry["width"] * crop["width"]), 104 / (entry["height"] * crop["height"]))
            width, height = entry["width"] * factor, entry["height"] * factor
            left = -crop["x"] * width + (88 - crop["width"] * width) / 2
            top = -crop["y"] * height + (104 - crop["height"] * height) / 2
            image_style = (f"position:absolute;width:{width / 88 * 100:.3f}%;height:{height / 104 * 100:.3f}%;"
                           f"left:{left / 88 * 100:.3f}%;top:{top / 104 * 100:.3f}%;max-width:none")
        else:
            image_style = "width:100%;height:100%;object-fit:cover;object-position:center"
        st.html(f'<div class="sx-photo-window"><img src="data:{mime};base64,{encoded}" '
                f'alt="Portrait of {_html(period["player_name"])}" style="{image_style}"></div>')
        with st.expander("Portrait credit"):
            st.markdown(_md(entry["attribution"]))
            st.link_button(_md(entry["licence"]), entry["licence_url"])
            st.link_button("Source photograph", entry["source_page"])
            st.caption(_md("Portrait date: " + (entry["portrait_date"] or "not established") +
                       ". This image is not evidence of the selected season."))
            if crop:
                st.caption("Display cropped for recognition; the approved cached photograph is unchanged.")
    else:
        st.html(f'<div class="sx-avatar" role="img" aria-label="Portrait unavailable for {_html(period["player_name"])}">'
                f'{_html(initials(period["player_name"]))}</div>')


def _profile(period, bundle):
    st.caption(_md(f"{period['competition_name']} · {period['identity']['stage']} · {period['position'] or 'Position unavailable'}"))
    st.caption(f"{period['minutes']:,.1f} {_exposure_word(period)} minutes · {period['appearances']} appearances · "
               f"{period['period_start']} to {period['period_end']}")
    specs = bundle["model"]["feature_specs"]
    st.dataframe(pd.DataFrame([{"Activity": f["label"], "Value": period["features"].get(f["key"]),
                                "Unit": _unit(f["unit"])} for f in specs]), hide_index=True, width="stretch")
    metrics = period["context"].get("metrics", {})
    counts = period["context"].get("source_counts", {})
    if counts:
        st.write("Source event counts")
        st.dataframe(pd.DataFrame([{"Event count": key, "Value": value} for key, value in counts.items()]),
                     hide_index=True, width="stretch")
    if metrics:
        st.write("Recorded counts and context")
        st.dataframe(pd.DataFrame([{"Metric": k, "Value": v.get("value"), "Unit": v.get("unit"),
                                    "Unavailable reason": v.get("reason")} for k, v in metrics.items()]),
                     hide_index=True, width="stretch")
    st.caption("Activity rates use source exposure. Counts, efficiency and output are separate from style distance.")
    st.json({"identity": period["identity"], "period_start": period["period_start"],
             "period_end": period["period_end"], "spell": period["spell_id"], "coverage": period["coverage"]}, expanded=False)


def _save(period, bundle, key):
    name = st.session_state["sx_list"]
    shortlist = next(x for x in st.session_state["sx_workspace"]["lists"] if x["name"] == name)
    saved = any(e["period_id"] == period["period_id"] for e in shortlist["entries"])
    if st.button("Saved" if saved else "Save player", key=key, disabled=saved, width="stretch"):
        st.session_state["sx_workspace"] = ws.add_entry(st.session_state["sx_workspace"], name,
            ws.make_entry(period, bundle["dataset_id"], bundle["model"]["model_id"]))
        st.session_state.pop("sx_prepared_workspace", None)
        st.session_state.pop("sx_undo", None)
        st.rerun()


def _explanation(pair):
    rows = [{"Activity": f["label"], "Reference": f["reference"], "Candidate": f["candidate"],
             "Difference": f["raw_delta"], "Scale": f["scale"], "Weight": f["weight"],
             "Squared contribution": f["squared_distance_contribution"]} for f in pair["features"]]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"Contributions sum to {pair['distance_squared']:.12g}; distance is its square root, "
               f"{pair['distance']:.12g}. Differences are candidate minus reference.")
    st.json({"model_id": pair["model_id"], "transform_hash": pair["transform_hash"],
             "distance_squared": pair["distance_squared"]}, expanded=False)


def _compare_button(candidate_id, reference_id):
    current = st.session_state.get("sx_comparison", [])
    desired = list(dict.fromkeys([reference_id, *current, candidate_id]))
    already = candidate_id in current
    full = len(desired) > 4
    label = "In comparison" if already else "Comparison full" if full else "Compare"
    if st.button(label, key="sx_compare_" + candidate_id, disabled=already or full, width="stretch"):
        st.session_state["sx_comparison"] = desired
        st.rerun()


def _comparison_chart(selected, model):
    values = [{"Series": "Reference" if i == 0 else f"Candidate {i}",
               "Player / period": _period_label(p), "Feature": spec["key"], "Activity": spec["label"],
               "Value": p["features"].get(spec["key"]), "Unit": _unit(spec["unit"])}
              for i, p in enumerate(selected) for spec in model["feature_specs"]]
    frame = pd.DataFrame(values)
    specs = {spec["key"]: spec for spec in model["feature_specs"]}
    feature = st.selectbox("Activity to compare", list(specs),
                           format_func=lambda key: specs[key]["label"] + " · " + _unit(specs[key]["unit"]),
                           key=_control_key("sx_compare_activity"))
    dark = st.session_state.get("sx_appearance") == "Dark"
    ink, background = ("#edf3fb", "#192940") if dark else ("#172c47", "#f5f7fb")
    colors = ["#ffa28c", "#91bbf1", "#ccb0e2", "#c6da9a"] if dark else ["#a93625", "#2363af", "#76518c", "#536c32"]
    series = list(dict.fromkeys(frame["Series"]))
    chart = alt.Chart(frame[frame["Feature"] == feature]).mark_bar().encode(
        x=alt.X("Value:Q", title=_unit(specs[feature]["unit"])),
        y=alt.Y("Series:N", title=None, sort=series, axis=alt.Axis(labelLimit=105)),
        color=alt.Color("Series:N", legend=None, scale=alt.Scale(domain=series, range=colors)),
        tooltip=["Player / period", "Activity", "Value", "Unit"]
    ).properties(height=alt.Step(36), background=background).configure_axis(
        labelColor=ink, titleColor=ink, labelFontSize=14, titleFontSize=14).configure_view(stroke=None)
    st.altair_chart(chart, width="stretch")
    with st.expander("Comparison table"):
        columns = ["Series", "Player / period", "Activity", "Value", "Unit"]
        head = "".join(f'<th scope="col">{_html(name)}</th>' for name in columns)
        rows = "".join("<tr>" + "".join(f"<td>{_html(row[name])}</td>" for name in columns) + "</tr>"
                       for row in values)
        st.html('<div class="sx-table-scroll" role="region" tabindex="0" aria-label="Complete comparison values">'
                '<table><caption>Complete comparison values</caption><thead><tr>' + head + '</tr></thead><tbody>' + rows + '</tbody></table></div>')


def _find(bundle, capabilities, asset_root):
    periods, model = bundle["periods"], bundle["model"]
    index = index_periods(periods)
    reference_area, results_area = st.columns([1, 2.4], gap="large")
    with reference_area:
        with st.container(key="sx_reference"):
            st.subheader("Your reference")
            search = st.text_input("Player or club", value=st.session_state.get("sx_reference_search_saved", ""),
                                   key=_control_key("sx_reference_search"), max_chars=120,
                                   placeholder="Search a name or club")
            st.session_state["sx_reference_search_saved"] = search
            found = search_periods(periods, search)
            seasons = sorted({p["season_label"] for p in found}, reverse=True)
            if not seasons:
                st.info("No player-periods match. Try a name, club or accent-free spelling.")
                return
            remembered = st.session_state.get("sx_reference")
            preferred = st.session_state.get("sx_reference_season_saved")
            if preferred not in seasons and remembered in index:
                preferred = index[remembered]["season_label"]
            season = st.selectbox("Reference season", seasons, index=seasons.index(preferred) if preferred in seasons else 0,
                                   key=_choices_key("sx_reference_season", seasons))
            st.session_state["sx_reference_season_saved"] = season
            found = [p for p in found if p["season_label"] == season]
            options = [p["period_id"] for p in found]
            initial = remembered if remembered in options else _initial_reference(found, model)
            reference_id = st.selectbox("Player, club and period", options,
                                       index=options.index(initial),
                                       format_func=lambda k: _period_label(index[k]), key=_choices_key("sx_reference_id", options))
            st.session_state["sx_reference"] = reference_id
            reference = index[reference_id]
            _portrait(reference, bundle, asset_root)
            st.html(f'<p class="sx-name">{_html(reference["player_name"])}</p>')
            st.markdown(_md(reference["team_name"] + " · " + reference["season_label"]))
            st.caption(f"{reference['minutes']:,.0f} {_exposure_word(reference)} minutes · {reference['appearances']} appearances")
            st.caption(reference["period_start"] + " to " + reference["period_end"])
            st.caption(_md(reference["position"] or "Observed position unavailable"))
        with st.expander("Reference profile"):
            _profile(reference, bundle)
        _save(reference, bundle, "sx_save_reference")
    with results_area:
        st.title("Find a match")
        st.write("Start with a player. Follow the measured style.")
        c1, c2 = st.columns(2)
        with c1:
            season_options = sorted({p["season_label"] for p in periods}, reverse=True)
            target = st.multiselect("Candidate seasons", season_options, default=[season_options[0]], key=_control_key("sx_target_seasons"))
        with c2:
            leagues = sorted({p["competition_name"] for p in periods})
            league = st.multiselect("Competitions", leagues, key=_control_key("sx_target_leagues"), placeholder="All supported competitions")
        with st.expander("Refine the candidate pool"):
            period_mode = st.radio("Candidate period coverage", ("Full observed samples", "All explicit periods"),
                                   horizontal=True, key=_control_key("sx_period_mode"))
            f1, f2, f3 = st.columns(3)
            with f1:
                position = st.multiselect("Observed positions", sorted({p["position"] for p in periods if p["position"]}), key=_control_key("sx_positions"))
            with f2:
                minutes = st.number_input("Minimum " + _exposure_word({"feature_contract": model["feature_contract"]}) + " minutes", min_value=0, max_value=20000,
                                          value=int(model["eligibility"]["min_minutes"]), step=90, key=_control_key("sx_min_minutes"))
            with f3:
                age = st.number_input("Maximum verified age", min_value=16, max_value=60, value=60, key=_control_key("sx_max_age"))
            names = st.text_input("Candidate name or club", max_chars=120, key=_control_key("sx_candidate_search"))
            restrict_age = st.checkbox("Use verified age only", key=_control_key("sx_use_age"))
            selected_cluster = None
            if "clusters" in capabilities and model["clusters"]["available"]:
                cluster_names = {g["cluster"]: g["name"] for g in cluster_groups(model, [])["groups"]}
                selected_cluster = st.selectbox("Style group", [None, *cluster_names],
                    format_func=lambda value: "All style groups" if value is None else cluster_names[value], key=_control_key("sx_cluster_filter"))
            st.caption("Missing age stays unavailable. Age and position narrow the pool; they are not style dimensions.")
        filters = {"period_ids": [p["period_id"] for p in periods if p["season_label"] in target
                    and (not league or p["competition_name"] in league)], "min_minutes": minutes,
                   "search": names}
        if period_mode == "Full observed samples":
            spans = {}
            for period in periods:
                key = (period["person_id"], period["identity"]["provider"], period["identity"]["competition_id"],
                       period["identity"]["season"], period["identity"]["stage"], period["identity"]["team_id"], period["spell_id"])
                span = (period["period_start"], period["period_end"])
                previous = spans.get(key)
                if previous is None or (span[0] <= previous[0] and span[1] >= previous[1]):
                    spans[key] = (*span, period["period_id"])
            full = {span[2] for span in spans.values()}
            filters["period_ids"] = [pid for pid in filters["period_ids"] if pid in full]
        if position:
            filters["positions"] = position
        if restrict_age:
            filters["max_age"] = age
        if selected_cluster is not None:
            filters["cluster"] = selected_cluster
        if "retrieval" not in capabilities:
            st.info("Matching is unavailable for this model scope. Profiles remain available in the reference panel.")
            return
        result = retrieve(model, periods, reference_id, filters=filters, limit=12)
        if result["reference_reasons"]:
            st.warning("This reference has insufficient exposure, incomplete features or an unsupported scope. Choose another period.")
            return
        st.caption(f"{result['filtered_count']:,} eligible candidates · closest 12 shown · lower distance is closer activity. "
                   "The same person is excluded across spells and seasons.")
        st.caption("Reference and target use this model’s fixed feature space. Seasons from incompatible model packs remain unavailable.")
        if not result["matches"]:
            st.info("No eligible candidates in this target pool. Choose a supported season or loosen a filter.")
        with st.container(key="sx_match_results"):
            for pair in result["matches"]:
                candidate = index[pair["candidate_id"]]
                portrait, detail, action = st.columns([.7, 3.4, 1.9], gap="small")
                with portrait:
                    _portrait(candidate, bundle, asset_root)
                with detail:
                    tie = " (tie)" if pair["tie_size"] > 1 else ""
                    st.html(f'<div class="sx-result-head"><span class="sx-rank">{pair["rank"]}{tie}</span>'
                            f'<div><p class="sx-name">{_html(candidate["player_name"])}</p>'
                            f'<p class="sx-meta">{_html(candidate["team_name"])} · {_html(candidate["season_label"])} · '
                            f'{candidate["minutes"]:,.0f} min</p></div></div>')
                    by_key = {f["key"]: f for f in pair["features"]}
                    largest = by_key[pair["largest_differences"][0]]
                    nearest = next(f for key in pair["closest_features"] for f in [by_key[key]] if f["key"] != largest["key"])
                    if all(f["raw_delta"] == 0 for f in pair["features"]):
                        st.caption("All measured activity values match in this model.")
                    else:
                        direction = "higher" if largest["raw_delta"] > 0 else "lower" if largest["raw_delta"] < 0 else "matching"
                        st.caption(f"Closest on {nearest['label'].lower()}; {direction} {largest['label'].lower()}.")
                    st.caption(candidate["period_start"] + " to " + candidate["period_end"])
                with action:
                    with st.container(horizontal=True, gap="small"):
                        st.html(f'<div class="sx-distance-block"><p class="sx-distance">{pair["distance"]:.3f}</p>'
                                '<p class="sx-distance-label">style distance</p></div>', width="content")
                        _save(candidate, bundle, "sx_save_" + candidate["period_id"])
                        _compare_button(candidate["period_id"], reference_id)
                with st.expander(_md("Profile and match detail · " + candidate["player_name"])):
                    _explanation(pair)
                    _profile(candidate, bundle)
                st.divider()
        with st.expander("Pool and method details"):
            st.write("Search spans all eligible groups. Filters keep the original training transform fixed.")
            st.caption(f"Provisional screen: {model['eligibility']['min_minutes']:g} minutes and "
                       f"{model['eligibility']['min_appearances']} appearances. Partial samples and source-minute conventions matter.")
            st.write(dict(Counter(reason for item in result["excluded"] for reason in item["reasons"])))


def _groups(bundle, capabilities, asset_root):
    st.title("Style groups")
    st.write("Learned activity patterns, explained through their measured tendencies.")
    if "clusters" not in capabilities:
        st.info("Groups are unavailable for this approved scope. Individual matching may still be supported.")
        return
    model, periods = bundle["model"], bundle["periods"]
    groups = cluster_groups(model, periods)
    if not groups["available"]:
        st.info("No grouping passed the model’s separation, size and stability checks. Individual matching remains available.")
        return
    index = index_periods(periods)
    labels = {g["cluster"]: g["name"] for g in groups["groups"]}
    selected = st.selectbox("Activity group", list(labels), format_func=labels.get, key=_control_key("sx_group"))
    group = next(g for g in groups["groups"] if g["cluster"] == selected)
    _heading(group["name"])
    st.caption(f"{group['size']} compatible player-periods. A measured pattern, not an inferred tactical role.")
    st.caption("Higher and lower compare the group centroid with the original training pool.")
    st.dataframe(pd.DataFrame([{"Activity": f["label"], "Typical value": f["centroid_value"],
                                "Unit": _unit(f["unit"]), "Compared with training pool": f["direction"].capitalize()}
                               for f in group["signatures"]]), hide_index=True, width="stretch")
    st.write("Representative player-periods")
    for pid in group["representatives"][:3]:
        player = index[pid]
        c1, c2, c3 = st.columns([1, 4, 1.5])
        with c1:
            _portrait(player, bundle, asset_root)
        with c2:
            st.markdown(_md(_period_label(player)))
        with c3:
            _save(player, bundle, "sx_group_save_" + pid)
    with st.expander("All members"):
        st.dataframe(pd.DataFrame([{"Player": index[pid]["player_name"], "Club": index[pid]["team_name"],
                                    "Season": index[pid]["season_label"], "Minutes": index[pid]["minutes"]}
                                   for pid in group["members"]]), hide_index=True, width="stretch")
    if st.checkbox("Show the style map", key="sx_show_map"):
        points = []
        for period in periods[:10000]:
            if not eligibility(model, period):
                xy = project_period(model, period)
                points.append({"Player": period["player_name"], "Club": period["team_name"], "Season": period["season_label"],
                               "PCA 1": xy[0], "PCA 2": xy[1], "Group": str(predict_cluster(model, period) + 1)})
        st.caption(model["projection"]["label"] + " This is not a pitch or positional map.")
        st.altair_chart(alt.Chart(pd.DataFrame(points)).mark_circle(size=45).encode(
            x="PCA 1:Q", y="PCA 2:Q", color="Group:N", tooltip=["Player", "Club", "Season"]), width="stretch")
        with st.expander("Map table"):
            st.dataframe(pd.DataFrame(points), hide_index=True, width="stretch")


def _compare(bundle, capabilities, asset_root):
    st.title("Compare player-periods")
    if "retrieval" not in capabilities:
        st.info("Comparison distances are unavailable for this approved scope. No cross-player distance is computed.")
        return
    model, periods = bundle["model"], bundle["periods"]
    index = index_periods(periods)
    ids = [p["period_id"] for p in periods if not eligibility(model, p)]
    current = [pid for pid in st.session_state.get("sx_comparison", []) if pid in ids]
    if "sx_comparison" in st.session_state and st.session_state["sx_comparison"] != current:
        st.session_state["sx_comparison"] = current
    selected = st.multiselect("Choose two to four compatible periods", ids, default=current,
                               format_func=lambda p: _period_label(index[p]),
                               max_selections=4, key=_control_key("sx_comparison_picker"))
    st.session_state["sx_comparison"] = selected
    if len(selected) < 2:
        st.info("Choose at least two periods, or add a player from a match detail.")
        return
    chosen = [index[pid] for pid in selected]
    for i, (col, period) in enumerate(zip(st.columns(len(chosen)), chosen)):
        with col:
            st.caption("Reference" if i == 0 else f"Candidate {i}")
            _portrait(period, bundle, asset_root)
            _heading(period["player_name"])
            st.markdown(_md(period["team_name"] + " · " + period["season_label"]))
            st.caption(f"{period['minutes']:,.0f} {_exposure_word(period)} minutes · {period['appearances']} appearances")
            _save(period, bundle, "sx_compare_save_" + period["period_id"])
    _comparison_chart(chosen, model)
    for candidate in chosen[1:]:
        with st.expander(_md("Differences · " + candidate["player_name"] + " vs " + chosen[0]["player_name"])):
            if (candidate["person_id"] == chosen[0]["person_id"] or
                (candidate["identity"]["provider"], candidate["identity"]["player_id"]) ==
                (chosen[0]["identity"]["provider"], chosen[0]["identity"]["player_id"])):
                st.info("The same person is shown in different periods. Replacement distance is unavailable; the activity table remains descriptive.")
            else:
                _explanation(explain_pair(model, chosen[0], candidate))
    st.caption("These periods share one fixed model. Output, team context, sample coverage and video review remain separate.")


def _shortlists(bundle, capabilities):
    st.title("Your shortlists")
    st.write("Keep the player, period and observation together. Download your workspace to keep it between sessions.")
    workspace = st.session_state["sx_workspace"]
    with st.form("sx_new_list_form", clear_on_submit=True):
        name = st.text_input("New shortlist name", max_chars=ws.MAX_LIST_NAME)
        if st.form_submit_button("Create shortlist"):
            try:
                st.session_state["sx_workspace"] = ws.create_list(workspace, name)
                st.session_state["sx_list"] = name
                st.session_state["sx_pending_list"] = name
                st.session_state.pop("sx_prepared_workspace", None)
                st.session_state.pop("sx_undo", None)
                st.rerun()
            except DataError:
                st.error("Use a unique, non-empty shortlist name of at most 80 characters.")
    selected_name = st.session_state["sx_list"]
    entries = next(x["entries"] for x in workspace["lists"] if x["name"] == selected_name)
    index = index_periods(bundle["periods"])
    if not entries:
        st.info("No players saved in this list yet. Save a reference, match or group representative.")
    for entry in entries:
        pid = entry["period_id"]
        _heading(entry["player_name"])
        st.caption(_md(f"{entry['team_name']} · {entry['season_label']} · {entry['period_start']} to {entry['period_end']}"))
        if pid not in index or entry["dataset_id"] != bundle["dataset_id"]:
            st.info("This original period is unavailable in the current dataset. Its identity and note are preserved.")
        key = "sx_note_" + selected_name + "_" + pid
        st.text_area(_md("Observation · " + entry["player_name"]), value=entry["note"], max_chars=ws.MAX_NOTE,
                     key=key, on_change=_note_changed, args=(selected_name, pid, key))
        if st.button("Remove player", key="sx_remove_" + pid):
            updated, token = ws.remove_entry(st.session_state["sx_workspace"], selected_name, pid)
            st.session_state["sx_workspace"], st.session_state["sx_undo"] = updated, token
            st.session_state.pop("sx_prepared_workspace", None)
            st.rerun()
        st.divider()
    if entries and st.button("Clear this shortlist", key="sx_clear_list"):
        updated, token = ws.clear_list(st.session_state["sx_workspace"], selected_name)
        st.session_state["sx_workspace"], st.session_state["sx_undo"] = updated, token
        st.session_state.pop("sx_prepared_workspace", None)
        st.rerun()
    if st.session_state.get("sx_undo") and st.button("Undo removal or clear", key="sx_undo_button"):
        st.session_state["sx_workspace"] = ws.restore(st.session_state["sx_workspace"], st.session_state["sx_undo"])
        st.session_state.pop("sx_undo", None)
        st.session_state.pop("sx_prepared_workspace", None)
        st.rerun()
    workspace = st.session_state["sx_workspace"]
    if "export" not in capabilities:
        st.info("Workspace and report downloads are unavailable for this dataset’s approved scope. Your session notes remain editable.")
        _import_workspace(bundle, index)
        return
    st.caption("Prepare downloads after editing. This captures your latest observations in a portable snapshot.")
    if st.button("Prepare downloads", key="sx_prepare_downloads"):
        st.session_state["sx_prepared_workspace"] = ws.export_workspace(workspace)
    if "sx_prepared_workspace" not in st.session_state:
        _import_workspace(bundle, index)
        return
    prepared = ws.parse_workspace(st.session_state["sx_prepared_workspace"])
    st.caption("Downloads prepared from the saved workspace. Editing an observation requires a fresh snapshot.")
    d1, d2 = st.columns(2)
    with d1:
        st.download_button("Download workspace", st.session_state["sx_prepared_workspace"], "style-xi-workspace.json",
                           "application/json", key="sx_download_workspace", width="stretch")
    with d2:
        report = ws.export_report(prepared, periods=bundle["periods"], context={"dataset_label": bundle["dataset_id"],
            "model_id": bundle["model"]["model_id"], "feature_contract": bundle["model"]["feature_contract"],
            "source_credit": bundle["dataset_card"].get("source_credit", bundle["dataset_card"].get("credit", "")),
            "limitations": bundle["model_card"].get("limitations", []),
            "reference_period_id": st.session_state.get("sx_reference", "")},
            model=bundle["model"] if "retrieval" in capabilities else None)
        st.download_button("Download scouting report", report, "style-xi-scouting-report.md", "text/markdown",
                           key="sx_download_report", width="stretch")
    _import_workspace(bundle, index)


def _note_changed(list_name, period_id, widget_key):
    st.session_state["sx_workspace"] = ws.update_note(st.session_state["sx_workspace"], list_name,
                                                   period_id, st.session_state[widget_key])
    st.session_state.pop("sx_prepared_workspace", None)
    st.session_state.pop("sx_undo", None)


def _import_workspace(bundle, index):
    with st.expander("Import a saved workspace"):
        upload = st.file_uploader("Workspace JSON · at most 1 MiB", type=["json"], max_upload_size=1, key="sx_import_file")
        if upload:
            try:
                preview = ws.preview_import(upload.getvalue(), available_period_ids=set(index))
                st.write("Review this workspace before replacing the current session’s lists.")
                st.json({k: v for k, v in preview.items() if k != "workspace"})
                if st.button("Replace with this workspace", key="sx_apply_import"):
                    st.session_state["sx_workspace"] = preview["workspace"]
                    st.session_state["sx_list"] = preview["workspace"]["lists"][0]["name"]
                    st.session_state["sx_pending_list"] = st.session_state["sx_list"]
                    st.session_state.pop("sx_undo", None)
                    st.session_state.pop("sx_prepared_workspace", None)
                    for key in list(st.session_state):
                        if key.startswith("sx_note_"):
                            del st.session_state[key]
                    st.rerun()
            except DataError:
                st.error("This workspace is invalid or exceeds the limits. Your current notes are unchanged.")


def _model_data(bundle):
    st.title("Model & data")
    st.markdown(_md(bundle["model_card"].get("claim", "Measured statistical-style exploration.")))
    st.header("Available periods")
    summary = Counter((p["identity"]["provider"], p["competition_name"], p["season_label"]) for p in bundle["periods"])
    st.dataframe(pd.DataFrame([{"Source": k[0], "Competition": k[1], "Season": k[2], "Player-periods": v}
                               for k, v in sorted(summary.items())]), hide_index=True, width="stretch")
    st.caption("A calendar year can overlap two seasons. Choose the exact available season and date interval. "
               "Cross-source distances are unavailable without an evaluated common feature contract.")
    st.header("What the features measure")
    st.dataframe(pd.DataFrame(bundle["model"]["feature_specs"])[["label", "definition", "unit", "denominator"]],
                 hide_index=True, width="stretch")
    for title, card in (("Model card", bundle["model_card"]), ("Dataset card", bundle["dataset_card"]),
                         ("Training and evaluation diagnostics", {"training": bundle["model"]["training"],
                          "clusters": bundle["model"]["clusters"], "versions": bundle["model"]["versions"]})):
        with st.expander(title):
            st.json(card)
    st.header("Reading the result")
    st.write("The model uses one training-fitted transformation. Lower weighted Euclidean distance means closer measured activity. "
             "Feature contributions add to distance squared. K-Means groups describe activity tendencies and do not limit nearest search by default.")
    st.write("Similarity does not measure ability, price, transfer value or guaranteed tactical fit. Missing inputs remain unavailable. "
             "Recorded minutes and source definitions limit interpretation; compare exposure and watch the player.")
    st.caption("Typography: Barlow by The Barlow Project Authors, SIL Open Font License 1.1. Real portraits carry their own credits.")


def render_app():
    st.set_page_config(page_title="Style-XⅠ · Football styles", layout="wide", initial_sidebar_state="collapsed")
    if "sx_workspace" not in st.session_state:
        st.session_state["sx_workspace"] = ws.new_workspace()
        st.session_state["sx_list"] = "Shortlist"
    store, trust, config_error = None, None, False
    try:
        store, trust = _operator()
        active = store.active_ids() if store else []
    except DataError:
        config_error, store, trust, active = True, None, None, []
    choices = ["Fictional style lab"]
    if trust:
        choices.extend(k for k in active if not trust["artifacts"][k]["revoked"])
    with st.container(key="sx_header"):
        brand, dataset_control, settings_control = st.columns([2, 3, 1.7])
        with brand:
            st.html('<div class="sx-brand">Style<span>-XⅠ</span></div><p class="sx-brand-note">The measured game.</p>')
        with dataset_control:
            selected = st.selectbox("Dataset", choices, key="sx_dataset")
        with settings_control:
            with st.popover("Options", width="stretch"):
                lists = [x["name"] for x in st.session_state["sx_workspace"]["lists"]]
                if "sx_pending_list" in st.session_state:
                    st.session_state["sx_list_picker"] = st.session_state.pop("sx_pending_list")
                st.session_state["sx_list"] = st.selectbox("Save to shortlist", lists, key="sx_list_picker")
                appearance = st.selectbox("Appearance", ("Light", "Dark", "System"), key="sx_appearance")
    _style(appearance)
    if selected not in choices:
        st.error("This dataset is no longer active. Choose another available dataset; your notes are preserved.")
        return
    if config_error:
        st.warning("Approved local data is unavailable. The fictional example remains available; ask the local operator to verify its registration.")
    if selected == "Fictional style lab":
        bundle = demo_bundle()
        capabilities, asset_root = {"profiles", "retrieval", "clusters", "export"}, None
    else:
        try:
            entry = store.check_allowed(selected)
            bundle = registered_bundle(str(store.trust_file), store.expected_sha256, selected, entry["sha256"])
            capabilities = set(entry["capabilities"])
            if bundle["dataset_card"].get("historical") is True and "historical" not in capabilities:
                capabilities -= {"retrieval", "clusters"}
                st.info("Historical matching is unavailable for this approved scope. Descriptive profiles remain available.")
            asset_root = store.trust_file.parent / entry["directory"] / "assets"
        except (DataError, KeyError):
            st.error("This local dataset changed or was revoked. Choose the fictional example or ask the operator to restore an approved version.")
            return
    token = bundle["dataset_id"] + ":" + bundle["model"]["model_id"]
    if st.session_state.get("sx_data_token") != token:
        st.session_state["sx_widget_epoch"] = st.session_state.get("sx_widget_epoch", -1) + 1
        for key in ("sx_reference_search", "sx_reference_season", "sx_reference_id", "sx_target_seasons", "sx_target_leagues",
                    "sx_positions", "sx_min_minutes", "sx_max_age", "sx_candidate_search", "sx_use_age", "sx_group", "sx_comparison",
                    "sx_period_mode", "sx_compare_activity", "sx_comparison_picker", "sx_reference", "sx_reference_search_saved", "sx_reference_season_saved", "sx_cluster_filter"):
            st.session_state.pop(key, None)
        for key in ("sx_reference_id_choices", "sx_reference_id_revision", "sx_reference_season_choices", "sx_reference_season_revision"):
            st.session_state.pop(key, None)
        st.session_state["sx_data_token"] = token
    fictional = bundle["dataset_card"].get("fictional") is True
    st.caption(_md(("Fictional players and statistics · learn the workflow" if fictional else "Private statistical-style research · partial source coverage") +
               " · " + bundle["dataset_card"].get("coverage", "See Model & data for scope.")))
    with st.container(key="sx_navigation"):
        page = st.radio("Scouting navigation", PAGES, horizontal=True, key="sx_page", label_visibility="collapsed")
    if st.session_state.get("sx_comparison"):
        st.caption(f"Comparison · {len(st.session_state['sx_comparison'])} of 4 periods selected. Open Compare to review or change them.")
    try:
        if page == "Find a match":
            _find(bundle, capabilities, asset_root)
        elif page == "Style groups":
            _groups(bundle, capabilities, asset_root)
        elif page == "Compare":
            _compare(bundle, capabilities, asset_root)
        elif page == "Shortlists":
            _shortlists(bundle, capabilities)
        else:
            _model_data(bundle)
    except DataError:
        st.error("This operation is unavailable for the current data or workspace. Choose another supported period or switch dataset. Your saved notes are preserved.")
