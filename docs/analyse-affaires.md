# Analyse d'affaires — assistant d'enquête sur les alertes de fraude

Étude de cas **fictive**. Aucune institution réelle, aucun utilisateur réel et aucune donnée
réelle : les parties prenantes, les volumes et les coûts sont des hypothèses posées pour cadrer
la conception.

## 1. Besoin

Une institution financière fictive reçoit des paiements par carte. La fraude y est rare (environ
0,3 % des transactions du jeu synthétique) mais coûteuse. Les règles écrites à la main produisent
beaucoup de fausses alertes, et pour chaque alerte l'analyste doit reconstituer le contexte à la
main : historique du client, politique applicable, rédaction d'une note.

Problème à résoudre : **mettre les bonnes alertes devant l'analyste, avec leur contexte, sans lui
retirer la décision.**

### Hypothèses de travail

| Hypothèse | Valeur | Où elle est utilisée |
|---|---|---|
| Capacité d'examen | 20 alertes par jour | rappel et précision « au budget » |
| Coût d'examen d'une alerte | 6 $ | coût des politiques de décision |
| Coût d'une fraude manquée | montant + 25 $ | idem |

Ces valeurs sont inventées. Avec de vraies données, elles viendraient des opérations et des
finances, et la conclusion sur le seuil pourrait changer.

## 2. Parties prenantes

| Partie | Attente | Risque si on l'ignore |
|---|---|---|
| Analyste de la fraude | alertes utiles, contexte et note vérifiables | l'outil est contourné |
| Responsable de la lutte à la fraude | perte évitée, charge maîtrisée | seuil mal réglé |
| Clients | peu de blocages injustifiés | insatisfaction, plaintes |
| Conformité et vie privée | traçabilité, minimisation des données | non-conformité (Loi 25) |
| Sécurité de l'information | accès restreints, secrets protégés | fuite ou manipulation |
| Gestion du risque de modèle | validation, suivi de la dérive | modèle qui se dégrade en silence |

## 3. Options étudiées

| Option | Pour | Contre | Décision |
|---|---|---|---|
| A. Améliorer les règles | simple, explicable | rappel faible sur les cas variés | conservée comme référence |
| B. Modèle de pointage seul | meilleur classement | l'analyste reconstitue encore le contexte | partie de la solution |
| C. Modèle + agent d'enquête en lecture seule + décision humaine | contexte et note prêts à vérifier | coût d'API, risque d'erreur ou d'injection | **retenue** |
| D. Blocage automatique par l'agent | rapide | décision non contrôlée, injection à fort impact | écartée |

L'option C n'est acceptable qu'avec des garde-fous : outils en lecture seule limités au client
de l'alerte, citations vérifiées par le code, signalement des contenus suspects, journal des
décisions non modifiable.

## 4. Récits utilisateurs et critères d'acceptation

| Id | Récit | Critères d'acceptation | Preuve |
|---|---|---|---|
| US-1 | En tant qu'analyste, je veux une file d'alertes classée pour traiter d'abord ce qui compte. | Tri par perte attendue ; filtre par statut. | `test_analyst_flow_from_queue_to_decision` |
| US-2 | En tant qu'analyste, je veux comprendre pourquoi une alerte est levée. | Variables les plus influentes, en français, avec leur valeur et leur sens. | page d'analyse, `Bundle.explain` |
| US-3 | En tant qu'analyste, je veux une note d'enquête que je peux vérifier. | Chaque constat cite un résultat d'outil existant ; une citation inventée est refusée ; un chiffre introuvable est signalé. | `test_note_with_invented_source_is_sent_back` |
| US-4 | En tant qu'analyste, je veux décider moi-même et le justifier. | L'agent ne change aucun statut ; justification obligatoire ; journal en ajout seulement. | `test_analyst_flow_from_queue_to_decision` |
| US-5 | En tant que responsable de la sécurité, je veux qu'un texte piégé n'oriente pas l'assistant. | Texte suspect retiré avant le modèle ; alerte marquée par le code. | `test_suspicious_content_is_set_by_code_not_by_the_model` |
| US-6 | En tant que système de paiement, je veux un score par transaction. | Entrée validée, clé d'API propre à ce rôle, doublon refusé. | `tests/test_api.py` |
| US-7 | En tant que gestionnaire du risque de modèle, je veux bloquer un modèle insuffisant. | La CI échoue sous les seuils. | `copilote gate` |
| US-8 | En tant que gestionnaire du risque de modèle, je veux voir la dérive. | PSI par variable et sur le score, avec un état. | `metrics.json`, rapport |

## 5. Carnet de produit priorisé (façon Scrum)

Priorité selon la valeur et la dépendance. « Fait » veut dire : testé et intégré au dépôt.

| Sprint | Élément | Priorité | Points | État |
|---|---|---|---|---|
| 1 | Données synthétiques reproductibles et variables sans fuite | Obligatoire | 5 | Fait |
| 1 | Référence par règles et métriques adaptées aux événements rares | Obligatoire | 3 | Fait |
| 2 | Comparaison de modèles, calibration, seuil de coût, MLflow | Obligatoire | 8 | Fait |
| 2 | Service de pointage (validation, clés, journaux, métriques) | Obligatoire | 5 | Fait |
| 3 | Agent d'enquête en lecture seule avec citations | Obligatoire | 8 | Fait |
| 3 | Défenses contre l'injection et scénarios d'évaluation | Obligatoire | 5 | Fait |
| 4 | Page d'analyse et journal des décisions | Important | 5 | Fait |
| 4 | Docker, CI, Terraform, exploitation | Important | 5 | Fait |
| 5 | Évaluer l'agent avec le vrai modèle et comparer les consignes v1 et v2 | Important | 3 | À faire (clé d'API requise) |
| 5 | Authentification des analystes par annuaire d'entreprise | Obligatoire avant tout usage réel | 5 | À faire |
| 6 | Réentraînement à partir des décisions, avec délai d'étiquetage | Souhaitable | 8 | À faire |
| 6 | Base gérée et déploiement à plusieurs répliques | Souhaitable | 5 | À faire |

Définition de « terminé » : critères d'acceptation vérifiés par un test ou une exécution,
`ruff`, `mypy` et `pytest` sans erreur, documentation à jour.
