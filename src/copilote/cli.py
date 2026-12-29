"""Command line entry point: data, train, gate, bootstrap, eval-agent, serve."""

import argparse
import json
import logging
import sys

from copilote.config import Settings
from copilote.data.generator import generate
from copilote.data.store import save


def _data_and_train(args: argparse.Namespace, settings: Settings) -> None:
    from copilote.modeling import report
    from copilote.modeling.train import train

    dataset = generate(seed=args.seed, n_customers=args.customers)
    save(dataset, settings.analytics_db, settings.labels_db)
    rate = len(dataset.fraud) / len(dataset.transactions)
    print(f"{len(dataset.transactions)} transactions, {len(dataset.fraud)} fraudes ({rate:.2%})")
    reports = settings.data_dir / "reports"
    metrics = train(
        dataset,
        settings.bundle_path,
        reports,
        seed=args.seed,
        tracking_uri=args.mlflow,
    )
    text = report.markdown(metrics)
    (reports / "results.md").write_text(text, encoding="utf-8")
    print(text)


def _gate(settings: Settings) -> None:
    from copilote.modeling.gate import check

    path = settings.data_dir / "reports" / "metrics.json"
    failures = check(json.loads(path.read_text(encoding="utf-8")))
    for failure in failures:
        print(f"ÉCHEC : {failure}")
    if failures:
        sys.exit(1)
    print("Seuils de qualité du modèle respectés.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="copilote")
    commands = parser.add_subparsers(dest="command", required=True)
    training = commands.add_parser("train", help="generate data, train and compare models")
    training.add_argument("--seed", type=int, default=42)
    training.add_argument("--customers", type=int, default=3000)
    training.add_argument("--mlflow", help="MLflow tracking URI, e.g. sqlite:///var/mlflow.db")
    commands.add_parser("gate", help="fail if the model is below the quality thresholds")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if isinstance(sys.stdout, type(sys.__stdout__)) and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    settings = Settings()
    if args.command == "train":
        _data_and_train(args, settings)
    elif args.command == "gate":
        _gate(settings)


if __name__ == "__main__":
    main()
