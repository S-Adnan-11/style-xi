"""Train a complete fictional model bundle without private data or a network."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from style_xi.artifacts import make_bundle, publish_candidate
from style_xi.features import registry
from style_xi.model import train_model
from style_xi.periods import make_period


def fictional_periods(count=60):
    """An explicit numerical fixture for training, periods and group interaction."""
    first = ("Lumen", "Mira", "Neri", "Pax", "Ivo", "Rémi", "Noa", "Aster", "Bram", "Cora")
    last = ("Ash", "Reed", "Lark", "Ember", "Vale", "Quill")
    clubs = ("Lantern Athletic", "Harbour FC", "Cedar Town", "Northbank", "Orchard United")
    competitions = ("English demo league", "Spanish demo league", "Italian demo league",
                    "German demo league", "French demo league")
    bases = ((76, 2, 8, 1, 2.8, 1.4), (34, 9, 14, 2.8, 1.3, .7), (22, 3, 5, 6, 1.1, .2))
    rows = []
    for person in range(count):
        for year in (2024, 2025):
            base = bases[person % 3]
            jitter = ((person // 3) % 10 - 4.5) * .17
            features = {spec["key"]: max(0, base[j] + jitter * (j + 1) / 3 +
                                        (year - 2024) * .06 * ((person + j) % 3 - 1))
                        for j, spec in enumerate(registry("highlightly-enriched-v1"))}
            rows.append(make_period(
                {"provider": "fictional", "competition_id": 900001 + person % 5, "season": year,
                 "stage": "regular", "team_id": 910000 + person % 5, "player_id": 920000 + person},
                period_start=f"{year}-08-01", period_end=f"{year+1}-05-31", spell_id="season",
                player_name=f"{first[person % len(first)]} {last[(person // len(first)) % len(last)]}",
                team_name=clubs[person % 5], competition_name=competitions[person % 5],
                season_label=f"{year}/{str(year+1)[-2:]}", position=("Midfielder", "Forward", "Defender")[person % 3],
                minutes=1350 + (person % 9) * 90, appearances=20,
                feature_contract="highlightly-enriched-v1", features=features,
                source_matches=[year * 100000 + match for match in range(1, 21)],
                source_snapshot_ids=["fictional-training-fixture-v1"],
                coverage={"fictional": True, "season_complete": False},
                context={"age": 19 + person % 15, "age_verified": True,
                         "scope_note": "Invented players and statistics; numerical workflow fixture."}))
    return rows


def build_demo():
    rows = fictional_periods()
    model = train_model(rows, training_ids=[p["period_id"] for p in rows if p["identity"]["season"] == 2024],
                        min_minutes=270, min_appearances=3, k_values=(2, 3, 4),
                        metadata={"claim": "Fictional numerical workflow", "seed": 41})
    return make_bundle("fictional-style-lab-v1", rows, model,
        model_card={"name": "Fictional activity model", "claim": "Invented data for learning the workflow.",
                    "evaluation": "Numerical fixture; no real football validation.",
                    "limitations": ["These people, clubs and statistics are invented.",
                                    "Groups describe measured activity, not tactical roles."]},
        dataset_card={"name": "Fictional style lab", "fictional": True,
                      "coverage": "60 invented players across two separate demonstration seasons.",
                      "credit": "No provider data or portraits included."})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", default="outputs/trained-fictional-bundle")
    args = parser.parse_args()
    print(publish_candidate(build_demo(), args.destination))
