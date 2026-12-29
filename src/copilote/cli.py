"""Command line entry point: data, train, gate, bootstrap, eval-agent, serve."""

import argparse
import io
import json
import logging
import secrets
import sys
from pathlib import Path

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


def _eval_agent(args: argparse.Namespace, settings: Settings) -> None:
    from copilote.agent.evals import run_scenarios, summary
    from copilote.agent.llm import make_client
    from copilote.credentials import has_credentials
    from copilote.modeling.model import Bundle

    client = make_client(settings, has_credentials())
    version = args.prompt or settings.prompt_version
    report = summary(run_scenarios(client, Bundle.load(settings.bundle_path), version))
    report |= {"model": client.model_name, "simulated": client.is_fake, "prompt_version": version}
    path = settings.data_dir / "reports" / f"agent-eval-{version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for row in report["results"]:
        status = "OK   " if row["passed"] else "ÉCHEC"
        print(f"{status} {row['id']:<24} {row['detail']} {' '.join(row['failed_checks'])}")
    label = " (MODÈLE SIMULÉ : teste le harnais, pas Claude)" if client.is_fake else ""
    print(
        f"{report['scenarios_passed']}/{report['scenarios']} scénarios, "
        f"{report['check_pass_rate']:.0%} des critères{label}"
    )
    if report["check_pass_rate"] < args.min_pass_rate:
        sys.exit(1)


def _bootstrap(args: argparse.Namespace, settings: Settings) -> None:
    from copilote.bootstrap import fill_alert_queue

    count = fill_alert_queue(settings, days=args.days, per_day=args.per_day)
    print(f"{count} alertes ajoutées à la file.")


def _keys(path: Path) -> None:
    """Write random local API keys to .env, without ever printing them."""
    if path.exists():
        print(f"{path} existe déjà : rien n'est modifié.")
        return
    path.write_text(
        f"COPILOTE_SCORING_KEY={secrets.token_urlsafe(32)}\n"
        f"COPILOTE_ANALYST_KEY={secrets.token_urlsafe(32)}\n",
        encoding="utf-8",
    )
    print(f"Clés locales écrites dans {path}.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="copilote")
    commands = parser.add_subparsers(dest="command", required=True)
    training = commands.add_parser("train", help="generate data, train and compare models")
    training.add_argument("--seed", type=int, default=42)
    training.add_argument("--customers", type=int, default=3000)
    training.add_argument("--mlflow", help="MLflow tracking URI, e.g. sqlite:///var/mlflow.db")
    commands.add_parser("gate", help="fail if the model is below the quality thresholds")
    evaluation = commands.add_parser("eval-agent", help="score the agent on fixed scenarios")
    evaluation.add_argument("--prompt", help="prompt version (default: configured one)")
    evaluation.add_argument("--min-pass-rate", type=float, default=0.9)
    queue = commands.add_parser("bootstrap", help="fill the alert queue with the last test days")
    queue.add_argument("--days", type=int, default=7)
    queue.add_argument("--per-day", type=int, default=20)
    commands.add_parser("keys", help="create .env with random API keys")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Windows consoles default to a legacy code page that cannot print the French reports.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    settings = Settings()
    if args.command == "train":
        _data_and_train(args, settings)
    elif args.command == "gate":
        _gate(settings)
    elif args.command == "eval-agent":
        _eval_agent(args, settings)
    elif args.command == "bootstrap":
        _bootstrap(args, settings)
    elif args.command == "keys":
        _keys(Path(".env"))


if __name__ == "__main__":
    main()
