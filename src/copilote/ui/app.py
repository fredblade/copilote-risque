"""Analyst page (French). Talks to the API only; it holds no data or model of its own.

Note text and data fields are rendered with st.text / tables, never as Markdown or HTML: a
hostile string must not be able to create a link or load a remote image.
"""

import json
import os
from typing import Any

import altair as alt
import httpx
import pandas as pd
import streamlit as st

API_URL = os.environ.get("COPILOTE_API_URL", "http://127.0.0.1:8710")
API_KEY = os.environ.get("COPILOTE_ANALYST_KEY", "")

RECOMMENDATIONS = {
    "escalader": "Escalader à l'équipe d'enquête",
    "demander_information": "Demander de l'information au client",
    "classer_legitime": "Classer comme légitime",
}
DECISIONS = {
    "fraude_confirmee": "Fraude confirmée",
    "legitime": "Légitime",
    "information_demandee": "Information demandée",
}
CONFIDENCE = {"faible": "faible", "moyenne": "moyenne", "elevee": "élevée"}


def call(method: str, path: str, **kwargs: Any) -> Any:
    try:
        response = httpx.request(
            method, f"{API_URL}{path}", headers={"X-API-Key": API_KEY}, timeout=180, **kwargs
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        st.error(f"Erreur {error.response.status_code} : {error.response.json().get('detail')}")
        st.stop()
    except httpx.HTTPError:
        st.error("Le service d'évaluation est injoignable.")
        st.stop()
    return response.json()


def show_explanation(explanation: list[dict[str, Any]]) -> None:
    st.subheader("Pourquoi cette alerte ?")
    st.caption("Contributions SHAP : une barre rouge augmente le risque, une bleue le diminue.")
    frame = pd.DataFrame(explanation)
    frame["sens"] = frame["contribution"].map(lambda c: "hausse" if c > 0 else "baisse")
    frame["variable"] = frame["label"] + " = " + frame["value"].map(lambda v: f"{v:g}")
    chart = (
        alt.Chart(frame)
        .mark_bar()
        .encode(
            x=alt.X("contribution:Q", title="Contribution"),
            y=alt.Y("variable:N", sort=None, title=None, axis=alt.Axis(labelLimit=420)),
            color=alt.Color(
                "sens:N",
                scale=alt.Scale(domain=["hausse", "baisse"], range=["#c0392b", "#2471a3"]),
                legend=None,
            ),
        )
    )
    st.altair_chart(chart, use_container_width=True)


def show_note(investigation: dict[str, Any]) -> None:
    note = investigation["note"]
    if investigation["simulated"]:
        st.warning(
            "MODÈLE SIMULÉ : note produite par un script déterministe, pas par Claude. "
            "Définir ANTHROPIC_API_KEY pour utiliser le vrai modèle."
        )
    if note["suspicious_content"]:
        st.error("Contenu suspect dans les données : possible tentative de manipulation.")
    st.text(note["summary"])
    st.markdown(
        f"**Recommandation :** {RECOMMENDATIONS[note['recommendation']]} "
        f"(confiance {CONFIDENCE[note['confidence']]})"
    )
    for finding in note["findings"]:
        st.text(f"• {finding['statement']}  [{', '.join(finding['sources'])}]")
    if note["policy_references"]:
        st.text("Politiques citées : " + ", ".join(note["policy_references"]))
    for question in note["open_questions"]:
        st.text(f"À vérifier : {question}")
    for warning in investigation["warnings"]:
        st.warning("Vérification automatique")
        st.text(warning)
    st.caption(
        f"Modèle : {investigation['model']} · consigne {investigation['prompt_version']} · "
        f"{investigation['created_at']}"
    )
    with st.expander("Sources citées (résultats bruts des outils)"):
        calls = {c.get("source_id"): c for c in investigation["tool_calls"]}
        for source_id, text in investigation["sources"].items():
            st.markdown(f"**{source_id}** — `{calls[source_id]['tool']}`")
            st.json(json.loads(text)["data"], expanded=False)


def main() -> None:
    st.set_page_config(page_title="Copilote Risque", layout="wide")
    st.title("Copilote Risque — file des alertes")
    st.caption("Données synthétiques et institution fictive. La décision revient à l'analyste.")

    status = st.sidebar.selectbox(
        "Statut", ["ouverte", "en_attente", "fraude", "legitime"], key="status"
    )
    alerts = call("GET", "/v1/alerts", params={"status": status})
    if not alerts:
        st.info("Aucune alerte avec ce statut.")
        return

    table = pd.DataFrame(alerts).rename(
        columns={
            "transaction_id": "Transaction",
            "customer_id": "Client",
            "occurred_at": "Date",
            "amount": "Montant ($)",
            "probability": "Probabilité",
        }
    )[["Transaction", "Client", "Date", "Montant ($)", "Probabilité"]]
    st.caption(f"{len(alerts)} alertes, triées par perte attendue (probabilité × montant).")
    st.dataframe(
        table.style.format({"Montant ($)": "{:.2f}", "Probabilité": "{:.1%}"}),
        hide_index=True,
        height=240,
    )

    identifier = st.selectbox(
        "Alerte à examiner", [a["transaction_id"] for a in alerts], key="alert"
    )
    detail = call("GET", f"/v1/alerts/{identifier}")

    # Full width: in a half column the figures get truncated on a laptop screen.
    transaction, merchant = detail["transaction"], detail["merchant"]
    first, second, third = st.columns(3)
    first.metric("Montant", f"{transaction['amount']:.2f} $")
    second.metric("Probabilité de fraude", f"{detail['alert']['probability']:.1%}")
    third.metric("Pays", transaction["country"])

    left, right = st.columns(2)
    with left:
        st.text(
            f"{merchant['name']} ({merchant['category']})\n"
            f"{transaction['occurred_at']} · {transaction['channel']} · "
            f"appareil {transaction['device_id']}\nMémo : {transaction['memo'] or '—'}"
        )
        show_explanation(detail["explanation"])
        with st.expander("Historique récent du client"):
            history = pd.DataFrame(detail["history"])
            if not history.empty:
                st.dataframe(
                    history[["occurred_at", "amount", "channel", "device_id", "country"]],
                    hide_index=True,
                )

    with right:
        st.subheader("Note d'enquête")
        if st.button("Lancer l'enquête de l'assistant", type="primary"):
            with st.spinner("Enquête en cours…"):
                detail["investigation"] = call("POST", f"/v1/alerts/{identifier}/investigation")
        if detail["investigation"]:
            show_note(detail["investigation"])
        else:
            st.info("Aucune enquête pour cette alerte.")

        st.subheader("Décision de l'analyste")
        for decision in detail["decisions"]:
            st.text(
                f"{DECISIONS[decision['decision']]} — {decision['analyst']} "
                f"({decision['decided_at']}) : {decision['justification']}"
            )
        with st.form("decision", clear_on_submit=True):
            choice = st.radio(
                "Décision", list(DECISIONS), format_func=DECISIONS.__getitem__, index=None
            )
            analyst = st.text_input("Votre nom")
            justification = st.text_area("Justification (10 caractères au minimum)")
            if st.form_submit_button("Enregistrer la décision"):
                if choice is None or len(analyst) < 2 or len(justification) < 10:
                    st.error("Choisir une décision, indiquer votre nom et justifier.")
                else:
                    call(
                        "POST",
                        f"/v1/alerts/{identifier}/decision",
                        json={
                            "decision": choice,
                            "analyst": analyst,
                            "justification": justification,
                        },
                    )
                    st.success("Décision enregistrée.")


main()
