"""Command-line entry points for baseline prediction and evaluation."""

import argparse
import json
from pathlib import Path

from . import (
    evaluate,
    evaluate_predictor,
    load_artifact,
    load_model_rows,
    load_rows,
    predict,
    save_artifact,
    train_model,
    write_html_report,
    write_json,
)
from .baseline import DEFAULT_MODEL, MODELS
from .predictors import EXTENDED_MODELS


def main(argv=None):
    parser = argparse.ArgumentParser(description="Module 3 demand forecast")
    commands = parser.add_subparsers(dest="command", required=True)

    evaluate_parser = commands.add_parser("evaluate", help="evaluate a Module 2 CSV")
    evaluate_parser.add_argument("--input", required=True)
    evaluate_parser.add_argument("--output", required=True)
    evaluate_source = evaluate_parser.add_mutually_exclusive_group()
    evaluate_source.add_argument("--model", choices=MODELS)
    evaluate_source.add_argument("--artifact")

    predict_parser = commands.add_parser("predict", help="forecast one targetless feature row")
    predict_parser.add_argument("--input", required=True)
    predict_parser.add_argument("--output", required=True)
    predict_source = predict_parser.add_mutually_exclusive_group()
    predict_source.add_argument("--model", choices=MODELS)
    predict_source.add_argument("--artifact")

    report_parser = commands.add_parser("report", help="create a visual HTML evaluation report")
    report_parser.add_argument("--input", required=True)
    report_parser.add_argument("--output", required=True)
    report_source = report_parser.add_mutually_exclusive_group()
    report_source.add_argument("--model", choices=MODELS)
    report_source.add_argument("--artifact")

    train_parser = commands.add_parser("train", help="tune and save an explicit model artifact")
    train_parser.add_argument("--train", required=True)
    train_parser.add_argument("--validation", required=True)
    train_parser.add_argument("--output", required=True)
    train_parser.add_argument("--model", choices=EXTENDED_MODELS, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "train":
            outcome = train_model(
                load_model_rows(args.train),
                load_model_rows(args.validation),
                model_id=args.model,
            )
            output = save_artifact(outcome, args.output)
            print(f"Generated model artifact: {output}")
            print(json.dumps(outcome.manifest, indent=2, allow_nan=False))
            return
        artifact = load_artifact(args.artifact) if args.artifact else None
        selected_model = args.model or DEFAULT_MODEL
        if args.command == "report":
            rows = load_model_rows(args.input) if artifact else load_rows(args.input)
            output = write_html_report(
                rows,
                args.output,
                model=selected_model,
                predictor=artifact.predictor if artifact else None,
            )
            print(f"Generated HTML report: {output}")
            return
        if args.command == "evaluate":
            result = (
                evaluate_predictor(load_model_rows(args.input), artifact.predictor)
                if artifact
                else evaluate(load_rows(args.input), model=selected_model)
            )
        else:
            with Path(args.input).open(encoding="utf-8") as stream:
                features = json.load(stream)
            result = (
                artifact.predictor.predict(features)
                if artifact
                else predict(features, model=selected_model)
            )
        write_json(result, args.output)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
