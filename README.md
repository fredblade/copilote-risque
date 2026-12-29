# Copilote Risque

Card-fraud detection platform with an **investigation agent** that prepares an alert file for a human analyst. The
analyst keeps the decision.

Portfolio project: fictional institution, **fully synthetic data**.

[Version française](README.fr.md)

## The problem

Fraud is rare and analysts can only review a limited number of alerts a day. The right ones must come first, with
an explanation, the context and the applicable policy, without automating the decision. The full framing
(stakeholders, options, user stories, product backlog) is in [docs/analyse-affaires.md](docs/analyse-affaires.md)
(French).

## Architecture

```mermaid
flowchart LR
    G[Synthetic<br/>generator] --> D[(data.db)]
    G --> L[(labels.db<br/>never read by the agent)]
    D --> T[Training<br/>point-in-time features]
    L --> T
    T --> M[Model + calibrator<br/>+ threshold]
    T --> F[(MLflow)]
    T --> Q{Quality<br/>gate}
    P[Payment system] -->|scoring key| A[FastAPI]
    M --> A
    D <--> A
    A --> O[(app.db<br/>alerts, decisions)]
    U[Analyst page<br/>Streamlit] -->|analyst key| A
    A --> AG[Investigation agent]
    AG -->|messages + tools| C[Claude API<br/>or offline model]
    AG --> S[(In-memory copy:<br/>one customer, SELECT only)]
    AG --> R[Fictional policies<br/>BM25 search]
```

## Run

Requires Docker. Ports used, on the local machine only: 8710 (API), 8711 (page), 8712 (MLflow, optional).

```bash
# (PowerShell or bash; in Git Bash, prefix with MSYS_NO_PATHCONV=1)
# 1. Build the image, then create .env with random keys
#    (or fill .env by hand with COPILOTE_SCORING_KEY and COPILOTE_ANALYST_KEY)
docker build -t copilote-risque:local .
docker run --rm --user root -v "${PWD}:/w" -w /w copilote-risque:local copilote keys
# 2. Generate data, train, check quality, fill the queue, start
docker compose up -d --build
# Optional: experiment tracking
docker compose --profile mlflow up -d mlflow
```

Analyst page (in French): <http://localhost:8711> · API documentation: <http://localhost:8710/docs>.

The first start trains the models (a few minutes).

Without Docker (Python 3.10):

```bash
python -m venv .venv && . .venv/Scripts/activate      # Linux/macOS: . .venv/bin/activate
pip install -c constraints.txt -e ".[train,ui,dev]"
copilote keys
copilote train --mlflow sqlite:///var/mlflow.db && copilote gate && copilote bootstrap
uvicorn copilote.service.api:create_app --factory --port 8710
# other terminal, with the analyst key from .env in COPILOTE_ANALYST_KEY:
streamlit run src/copilote/ui/app.py --server.port 8711
```

### Using the Claude API

```bash
echo "ANTHROPIC_API_KEY=..." >> .env         # your own key; usage is billed
docker compose up -d
copilote eval-agent --prompt v2              # then --prompt v1 to compare
```

Default model: `claude-opus-5-6` (override with `COPILOTE_MODEL_ID`), adaptive thinking, `medium` effort,
server-side fallback on refusal. Without a key, a built-in offline demo model is used.

## Results (synthetic data)

Seed 42: 325,146 transactions, 943 frauds (0.29%), 180 days. Chronological split (train 60%, calibration 15%,
validation 10%, test 15%). The test period has 48,672 transactions and 145 frauds. Full report (French):
[docs/resultats.md](docs/resultats.md).

| Approach (test) | PR-AUC [95% CI] | Recall at 20 alerts/day |
|---|---|---|
| Business rules | 0.304 [0.223, 0.392] | 37.9% |
| Isolation Forest (unsupervised) | 0.157 [0.117, 0.209] | 52.4% |
| Logistic regression | 0.858 [0.803, 0.903] | 93.8% |
| Gradient boosting | 0.880 [0.833, 0.917] | 91.7% |
| **Random forest (selected on validation)** | **0.905 [0.862, 0.944]** | 92.4% |

- **Calibration** (Platt): calibration error from 0.0045 to 0.0005.
- **Cost over the test period**: $19,509 with no alerts, $11,387 with the rules, $4,657 with the model at budget,
  **$2,922 with the cost threshold** chosen on validation (7.6 alerts a day).
- **Drift** injected at the end of the period: PSI between 0.10 and 0.18 ("watch") on online purchases, distance,
  new merchant, velocity and score.

### Agent evaluation

Eight hand-written scenarios (including two injection attempts) scored on the recommendation, tools used,
citations, French, injection flagging and the policy cited.

## Design choices

- **No leakage**: each feature only sees the past; the same code serves training and scoring; date-based split;
  the model is chosen on validation.
- **PR-AUC and recall at budget** rather than accuracy, which is useless at 0.3% positives.
- **The agent cannot break anything**: read-only tools, an in-memory database limited to the alert's customer, a
  SQLite authoriser, and a validated note (sources exist, figures checked).
- **Prompt injection**: pattern detection plus minimal permissions and a human decision. Details in
  [docs/exploitation-securite.md](docs/exploitation-securite.md) (French).
- **BM25** rather than a vector database: five short documents do not justify one.

## Verification

```bash
ruff check . && ruff format --check . && mypy && pytest
copilote gate          # thresholds: PR-AUC, recall at budget, calibration, gain over rules
copilote eval-agent
docker run --rm -v "${PWD}/infra:/infra" -w /infra hashicorp/terraform:1.13 init -backend=false
docker run --rm -v "${PWD}/infra:/infra" -w /infra hashicorp/terraform:1.13 validate
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs these checks, builds the image and passes on
GitHub (55 tests).

## Azure deployment

The [infra](infra) folder describes Azure Container Apps, Container Registry, Key Vault, managed identities and
logging, in a Canadian region. To deploy it:

1. `az login`, then `terraform init` and a `terraform apply -target` on the registry and vault.
2. Push the image to the registry; create the `scoring-key`, `analyst-key` and `anthropic-api-key` secrets in Key
   Vault (your account needs the *Key Vault Secrets Officer* role).
3. `terraform apply -var subscription_id=… -var suffix=… -var image_tag=… -var 'analyst_cidrs=["x.x.x.x/32"]'`.

## Skills demonstrated

| Skill | Where |
|---|---|
| Needs analysis, solution definition | `docs/analyse-affaires.md` |
| Quality of solutions and deliverables | `tests/`, CI, quality gate, agent evaluation |
| Tool, feature and module development | API, agent, analyst page, `copilote` CLI |
| Integrating new technologies (AI) | `src/copilote/agent/`: tool-using agent, versioned prompts |
| Data analysis and decision support | policy costs, alert budget, report |
| Data flows and analytics platform | generation → SQLite → features → model → service |
| Statistical models and experimentation | comparison, bootstrap intervals, calibration, MLflow, drift |
| Python, SQL | the whole project; `sandbox.py`, `store.py` |
| LLMs, prompting, agents | `investigator.py`, `prompts/`, `evals.py` |
| Cloud (Azure), automation | `infra/`, `compose.yaml`, `.github/workflows/` |
| Availability, performance, security, reliability | health checks, metrics, role keys, `docs/exploitation-securite.md` |
| Git, Agile/Scrum | small-step history, product backlog |
