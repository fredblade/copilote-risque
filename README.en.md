# Copilote Risque (English summary)

Card-fraud detection platform with a **tool-using investigation agent** that prepares an alert
file for a human analyst. Portfolio project: fictional institution, **synthetic data only**, so
no number here transfers to real fraud.

- Seeded generator with four fraud patterns (0.29 % positives) and injected late drift.
- Point-in-time features shared by training and serving; chronological split.
- Rules, logistic regression, random forest, gradient boosting and Isolation Forest compared,
  tracked in MLflow. Selected random forest: test PR-AUC 0.905 (rules: 0.304), 92 % recall at
  20 alerts per day, Platt calibration, SHAP explanations, PSI drift.
- FastAPI service (role API keys, validation, metrics, health checks), French Streamlit page.
- Claude agent with read-only tools (guarded SQL scoped to one customer, explanation, policy
  search), cited notes checked by code, prompt-injection defences, scenario evaluation.
- Docker Compose, GitHub Actions with a model quality gate, Azure Terraform.

**Not run against real services:** the Claude API (a deterministic, clearly labelled fake model
is used without a key), Azure (Terraform validated only) and GitHub Actions.

Run: see the commands in [README.md](README.md#démarrer). UI on <http://localhost:8711>, API on
<http://localhost:8710/docs>. UI and documentation are in French; code is in English.
