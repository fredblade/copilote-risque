# Copilote Risque

Plateforme de détection de fraude par carte avec un **agent d'enquête** qui prépare le dossier
d'une alerte pour un analyste. L'analyste garde la décision.

Projet de portfolio. Institution fictive, **données entièrement synthétiques** : aucun résultat
présenté ici ne dit quoi que ce soit de la fraude réelle.

[English summary](README.en.md)

## Le problème

La fraude est rare et les analystes ne peuvent examiner qu'un nombre limité d'alertes par jour.
Il faut mettre les bonnes en tête de file, expliquer pourquoi, rassembler le contexte et la
politique applicable, sans automatiser la décision. Le cadrage complet (parties prenantes,
options, récits et carnet de produit) est dans [docs/analyse-affaires.md](docs/analyse-affaires.md).

## Architecture

```mermaid
flowchart LR
    G[Générateur<br/>synthétique] --> D[(data.db)]
    G --> L[(labels.db<br/>jamais lu par l'agent)]
    D --> T[Entraînement<br/>variables à un instant donné]
    L --> T
    T --> M[Modèle + calibrateur<br/>+ seuil]
    T --> F[(MLflow)]
    T --> Q{Seuil de<br/>qualité}
    P[Système de paiement] -->|clé pointage| A[API FastAPI]
    M --> A
    D <--> A
    A --> O[(app.db<br/>alertes, décisions)]
    U[Page d'analyse<br/>Streamlit] -->|clé analyste| A
    A --> AG[Agent d'enquête]
    AG -->|messages + outils| C[API Claude<br/>ou modèle simulé]
    AG --> S[(Copie en mémoire :<br/>un seul client, SELECT seulement)]
    AG --> R[Politiques fictives<br/>recherche BM25]
```

## Démarrer

Prérequis : Docker. Ports utilisés, sur la machine locale seulement : 8710 (API), 8711 (page),
8712 (MLflow, facultatif).

```bash
# (PowerShell ou bash ; dans Git Bash, préfixer par MSYS_NO_PATHCONV=1)
# 1. Construire l'image, puis créer .env avec des clés aléatoires
#    (ou remplir .env à la main avec COPILOTE_SCORING_KEY et COPILOTE_ANALYST_KEY)
docker build -t copilote-risque:local .
docker run --rm --user root -v "${PWD}:/w" -w /w copilote-risque:local copilote keys
# 2. Générer les données, entraîner, vérifier la qualité, remplir la file, démarrer
docker compose up -d --build
# Facultatif : suivi des expériences
docker compose --profile mlflow up -d mlflow
```

Page d'analyse : <http://localhost:8711> · documentation de l'API : <http://localhost:8710/docs>.

Le premier démarrage entraîne les modèles (quelques minutes).

Sans Docker (Python 3.10) :

```bash
python -m venv .venv && . .venv/Scripts/activate      # Linux/macOS : . .venv/bin/activate
pip install -c constraints.txt -e ".[train,ui,dev]"
copilote keys
copilote train --mlflow sqlite:///var/mlflow.db && copilote gate && copilote bootstrap
uvicorn copilote.service.api:create_app --factory --port 8710
# autre terminal, avec la clé analyste de .env dans COPILOTE_ANALYST_KEY :
streamlit run src/copilote/ui/app.py --server.port 8711
```

### Avec le vrai modèle Claude

**Pas encore exécuté contre le service réel** : aucune clé n'était disponible. Le client est
vérifié seulement contre un transport HTTP simulé (forme de la requête et de la réponse).

```bash
echo "ANTHROPIC_API_KEY=..." >> .env         # clé créée par vous ; l'usage est facturé
docker compose up -d
copilote eval-agent --prompt v2              # puis --prompt v1 pour comparer
```

Modèle par défaut : `claude-opus-5-6` (`COPILOTE_MODEL_ID` pour en changer), réflexion
adaptative, effort `medium`, repli côté serveur en cas de refus. Sans clé, un **modèle simulé**
déterministe prend la place ; la page et les notes l'indiquent clairement.

## Résultats

Graine 42 : 325 146 transactions, 943 fraudes (0,29 %), 180 jours. Découpage chronologique
(entraînement 60 %, calibration 15 %, validation 10 %, test 15 %). Le test compte 48 672
transactions et 145 fraudes. Rapport complet : [docs/resultats.md](docs/resultats.md).

| Approche (test) | PR-AUC [IC 95 %] | Rappel à 20 alertes/jour |
|---|---|---|
| Règles métier | 0,304 [0,223 ; 0,392] | 37,9 % |
| Isolation Forest (sans étiquettes) | 0,157 [0,117 ; 0,209] | 52,4 % |
| Régression logistique | 0,858 [0,803 ; 0,903] | 93,8 % |
| Gradient boosting | 0,880 [0,833 ; 0,917] | 91,7 % |
| **Forêt aléatoire (retenue sur la validation)** | **0,905 [0,862 ; 0,944]** | 92,4 % |

Ces chiffres viennent de l'exécution sous Windows. Dans le conteneur Linux, avec la même graine,
les données et les découpages sont identiques, mais les modèles diffèrent légèrement : PR-AUC de
la forêt 0,904, rappel 91,0 %, coût au seuil 2 818 $.

- **Calibration** (Platt) : erreur de calibration de 0,0045 à 0,0005.
- **Coût sur la période de test** : 19 509 $ sans alerte, 11 387 $ avec les règles, 4 657 $ avec
  le modèle au budget, **2 922 $ avec le seuil de coût** choisi sur la validation (7,6 alertes par
  jour). La règle « perte attendue » (4 212 $) fait moins bien que le seuil unique ici.
- **Point faible** : la fraude discrète n'est détectée qu'à 50 %.
- **Dérive** injectée en fin de période : PSI entre 0,10 et 0,18 (« surveillance ») sur l'achat en
  ligne, la distance, le nouveau marchand, la vitesse et le score.

### Évaluation de l'agent

Huit scénarios écrits à la main (dont deux tentatives d'injection) notés sur la recommandation,
les outils utilisés, les citations, le français, le signalement d'injection et la politique
citée. **Avec le modèle simulé : 8/8.** Ce chiffre vérifie le harnais et les garde-fous ; il ne
mesure pas la qualité de Claude, et les consignes v1 et v2 donnent forcément le même résultat.

## Choix à expliquer

- **Pas de fuite** : chaque variable ne voit que le passé ; le même code sert à l'entraînement et
  au service ; découpage par date ; le modèle est choisi sur la validation.
- **PR-AUC et rappel au budget** plutôt que l'exactitude, inutile à 0,3 % de positifs.
- **L'agent ne peut rien casser** : outils en lecture seule, base en mémoire limitée au client de
  l'alerte, autorisateur SQLite, note validée (sources existantes, chiffres vérifiés).
- **Injection** : détection par motifs (contournable) doublée de droits minimaux et d'une décision
  humaine. Détails dans [docs/exploitation-securite.md](docs/exploitation-securite.md).
- **BM25** plutôt qu'une base vectorielle : cinq documents courts ne la justifient pas.

## Vérification

```bash
ruff check . && ruff format --check . && mypy && pytest
copilote gate          # seuils : PR-AUC, rappel au budget, calibration, gain sur les règles
copilote eval-agent
docker run --rm -v "${PWD}/infra:/infra" -w /infra hashicorp/terraform:1.13 init -backend=false
docker run --rm -v "${PWD}/infra:/infra" -w /infra hashicorp/terraform:1.13 validate
```

La CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) exécute ces contrôles et construit
l'image. **Elle n'a pas encore tourné sur GitHub** ; les mêmes commandes passent en local sous
Windows et dans un conteneur Linux (55 tests).

## Déploiement Azure

Le dossier [infra](infra) décrit Azure Container Apps, Container Registry, Key Vault, identités
gérées et journaux, région Canada. **Validé avec `terraform validate` seulement ; jamais
planifié ni appliqué.** Pour l'essayer (compte et frais à votre charge) :

1. `az login`, puis `terraform init` et un `terraform apply -target` sur le registre et le coffre.
2. Pousser l'image dans le registre ; créer les secrets `scoring-key`, `analyst-key` et
   `anthropic-api-key` dans Key Vault (votre compte doit avoir le rôle *Key Vault Secrets
   Officer*).
3. `terraform apply -var subscription_id=… -var suffix=… -var image_tag=… -var 'analyst_cidrs=["x.x.x.x/32"]'`.

## Qualifications de l'offre

| Qualification | Où la voir |
|---|---|
| Analyse des besoins, définition de solutions | `docs/analyse-affaires.md` |
| Qualité des solutions et livrables | `tests/`, CI, seuil de qualité, évaluation de l'agent |
| Développement d'outils, fonctionnalités, modules | API, agent, page d'analyse, CLI `copilote` |
| Intégration de nouvelles technologies (IA) | `src/copilote/agent/` : agent à outils, consignes versionnées |
| Analyse de données et aide à la décision | coût des politiques, budget d'alertes, rapport |
| Flux de données et plateforme analytique | génération → SQLite → variables → modèle → service |
| Modèles statistiques et expérimentation | comparaison, intervalles bootstrap, calibration, MLflow, dérive |
| Python, SQL | tout le projet ; `sandbox.py`, `store.py` |
| LLM, ingénierie de requêtes, agents | `investigator.py`, `prompts/`, `evals.py` |
| Infonuagique (Azure), automatisation | `infra/`, `compose.yaml`, `.github/workflows/` |
| Disponibilité, performance, sécurité, fiabilité | contrôles de santé, métriques, clés par rôle, `docs/exploitation-securite.md` |
| Git, méthodes Agile/Scrum | historique par petites étapes, carnet de produit |

Non couvert par ce projet : C#/.NET, TypeScript/Angular, Databricks, Snowflake, Power BI.

## Limites

- **Données synthétiques** : les scores élevés viennent de motifs que le générateur a lui-même
  plantés. La distance au domicile et l'appareil inconnu dominent, ce qui est un artefact.
- Étiquettes supposées connues immédiatement ; en réalité elles arrivent avec des semaines de
  retard et sont incomplètes.
- Les intervalles bootstrap traitent les lignes comme indépendantes alors que les fraudes d'un
  même épisode sont liées : ils sont optimistes. 145 fraudes en test, c'est peu.
- Agent jamais évalué avec un vrai modèle de langage.
- SQLite, une seule réplique, pas d'authentification individuelle : démonstration, pas production.
