"""FastAPI service: scoring for the payment system, investigation for the analyst."""

import hmac
import logging
from collections.abc import Callable
from datetime import timezone
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import SecretStr

from copilote.agent.investigator import InvestigationFailed, investigate
from copilote.agent.llm import LLMClient, make_client
from copilote.agent.retrieval import PolicyIndex
from copilote.agent.tools import CaseTools
from copilote.config import Settings
from copilote.credentials import has_credentials
from copilote.data.store import Repository
from copilote.domain import Transaction, format_time
from copilote.modeling.features import features_at
from copilote.modeling.model import Bundle
from copilote.service.appstore import AppStore
from copilote.service.observability import Metrics, configure_logging, instrument
from copilote.service.schemas import DecisionIn, ScoreOut, TransactionIn

log = logging.getLogger("copilote.api")

key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require(expected: SecretStr) -> Callable[..., None]:
    def check(provided: Annotated[str | None, Depends(key_header)] = None) -> None:
        secret = expected.get_secret_value()
        if not secret:
            raise HTTPException(503, "Clé d'API non configurée sur le serveur.")
        if provided is None or not hmac.compare_digest(provided.encode(), secret.encode()):
            raise HTTPException(401, "Clé d'API absente ou invalide.")

    return check


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging()
    repository = Repository(settings.analytics_db)
    store = AppStore(settings.app_db)
    bundle = Bundle.load(settings.bundle_path)
    client = llm or make_client(settings, has_credentials())
    policies = PolicyIndex()
    metrics = Metrics()

    app = FastAPI(title="Copilote Risque", version=bundle.version)
    instrument(app, metrics)
    scoring = Depends(require(settings.scoring_key))
    analyst = Depends(require(settings.analyst_key))

    def find_alert(transaction_id: str) -> tuple[dict[str, Any], Transaction]:
        alert = store.alert(transaction_id)
        transaction = repository.transaction(transaction_id)
        if alert is None or transaction is None:
            raise HTTPException(404, "Alerte introuvable.")
        return alert, transaction

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(response: Response) -> dict[str, Any]:
        available = repository.ready()
        response.status_code = 200 if available else 503
        return {
            "status": "ok" if available else "indisponible",
            "model_version": bundle.version,
            "llm": client.model_name,
            "simulated_llm": client.is_fake,
        }

    @app.get("/metrics")
    def prometheus() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    @app.post("/v1/score", response_model=ScoreOut, dependencies=[scoring])
    def score(body: TransactionIn) -> ScoreOut:
        customer = repository.customer(body.customer_id)
        merchant = repository.merchant(body.merchant_id)
        if customer is None or merchant is None:
            raise HTTPException(422, "Client ou marchand inconnu.")
        fields = body.model_dump()
        # The store holds naive UTC: convert an offset-aware time rather than dropping its offset.
        moment = body.occurred_at
        if moment.tzinfo is not None:
            moment = moment.astimezone(timezone.utc).replace(tzinfo=None)  # noqa: UP017
        fields["occurred_at"] = format_time(moment)
        transaction = Transaction(**fields)
        if not repository.record(transaction):
            raise HTTPException(409, "Transaction déjà reçue.")
        history = repository.history(body.customer_id, transaction.occurred_at)
        probability = bundle.probability(features_at(history, transaction, customer, merchant))
        metrics.scores.observe(probability)
        flagged = probability >= bundle.threshold
        if flagged:
            store.add_alerts(
                [(body.transaction_id, body.customer_id, transaction.occurred_at,
                  body.amount, probability)]
            )  # fmt: skip
        return ScoreOut(
            transaction_id=body.transaction_id,
            probability=probability,
            threshold=bundle.threshold,
            alert=flagged,
            model_version=bundle.version,
        )

    @app.get("/v1/alerts", dependencies=[analyst])
    def alerts(
        status: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 100
    ) -> list[dict[str, Any]]:
        return store.alerts(status, limit)

    @app.get("/v1/alerts/{transaction_id}", dependencies=[analyst])
    def alert_detail(transaction_id: str) -> dict[str, Any]:
        alert, transaction = find_alert(transaction_id)
        history = repository.history(transaction.customer_id, transaction.occurred_at)
        customer = repository.customer(transaction.customer_id)
        merchant = repository.merchant(transaction.merchant_id)
        if customer is None or merchant is None:
            raise HTTPException(404, "Client ou marchand introuvable.")
        features = features_at(history, transaction, customer, merchant)
        return {
            "alert": alert,
            "transaction": transaction.__dict__,
            "merchant": merchant.__dict__,
            "explanation": bundle.explain(features, top=8),
            "history": [tx.__dict__ for tx in history[-15:]],
            "investigation": store.investigation(transaction_id),
            "decisions": store.decisions(transaction_id),
        }

    @app.post("/v1/alerts/{transaction_id}/investigation", dependencies=[analyst])
    def run_investigation(transaction_id: str) -> dict[str, Any]:
        _, transaction = find_alert(transaction_id)
        tools = CaseTools(repository, bundle, policies, transaction)
        try:
            result = investigate(client, tools, settings.prompt_version)
        except InvestigationFailed as error:
            metrics.investigations.labels("failed").inc()
            raise HTTPException(502, f"Enquête non aboutie : {error}") from error
        except Exception as error:  # provider outage, quota, network
            metrics.investigations.labels("error").inc()
            log.exception("investigation failed alert=%s", transaction_id)
            raise HTTPException(502, "Le service de modèle de langage a échoué.") from error
        metrics.investigations.labels("succeeded").inc()
        payload = result.to_dict()
        store.save_investigation(transaction_id, payload)
        return payload

    @app.post("/v1/alerts/{transaction_id}/decision", dependencies=[analyst])
    def decide(transaction_id: str, body: DecisionIn) -> dict[str, str]:
        find_alert(transaction_id)
        store.decide(transaction_id, body.decision, body.justification, body.analyst)
        return {"status": "enregistrée"}

    return app
