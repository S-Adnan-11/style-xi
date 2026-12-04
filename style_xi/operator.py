"""Local operator commands; these are deliberately absent from the web app."""

import argparse
import json
from .artifacts import ArtifactStore, make_bundle, publish_candidate, read_document
from .storage import DataError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build, verify and switch local style bundles.")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Package derived periods, a numeric model and cards.")
    build.add_argument("--periods", required=True)
    build.add_argument("--model", required=True)
    build.add_argument("--cards", required=True)
    build.add_argument("--dataset-id", required=True)
    build.add_argument("--destination", required=True)
    build.add_argument("--assets", help="Optional operator-owned approved raster cache.")
    for action in ("verify", "activate", "rollback", "restore"):
        command = commands.add_parser(action)
        command.add_argument("--trust", required=True, help="Operator-owned trust JSON.")
        command.add_argument("--expected-sha256", required=True, help="Independent trust-file digest.")
        if action == "activate":
            command.add_argument("--artifact-id", required=True, action="append",
                                 help="Repeat to activate compatible model packs together.")
        elif action in ("verify", "restore"):
            command.add_argument("--artifact-id", required=True)
        if action == "restore":
            command.add_argument("--destination", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            rows = read_document(args.periods)["periods"]
            model = read_document(args.model, maximum=4 * 1024 * 1024)
            cards = read_document(args.cards, maximum=4 * 1024 * 1024)
            packet = make_bundle(args.dataset_id, rows, model, model_card=cards["model_card"],
                                 dataset_card=cards["dataset_card"], assets=cards.get("assets", []))
            result = publish_candidate(packet, args.destination, asset_source=args.assets)
        else:
            store = ArtifactStore(args.trust, args.expected_sha256)
            if args.command == "verify":
                packet = store.load(args.artifact_id)
                result = {"dataset_id": packet["dataset_id"], "periods": len(packet["periods"]),
                          "model_id": packet["model"]["model_id"]}
            elif args.command == "activate":
                result = {"active": store.activate(args.artifact_id[0]) if len(args.artifact_id) == 1
                          else store.activate_many(args.artifact_id)}
            elif args.command == "rollback":
                result = {"active": store.rollback()}
            else:
                result = store.restore(args.artifact_id, args.destination)
        print(json.dumps(result, sort_keys=True))
    except (DataError, OSError, KeyError, TypeError, ValueError) as error:
        # Do not echo operator paths, parser payloads or source contents.
        code = str(error) if isinstance(error, DataError) else "operator_input_unavailable"
        parser.exit(2, code + "\n")


if __name__ == "__main__":
    main()
