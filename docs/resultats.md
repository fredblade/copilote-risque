# Résultats (données synthétiques)

Généré par `copilote train`. Ces chiffres ne disent rien de la fraude réelle.

Découpage chronologique : train 194805 lignes (563 fraudes), calibration 49050 lignes (135 fraudes), validation 32619 lignes (100 fraudes), test 48672 lignes (145 fraudes).

Modèle retenu (PR-AUC de validation) : **Forêt aléatoire**.

## Comparaison sur la période de test (20 alertes par jour)

| Approche | PR-AUC | IC 95 % | Rappel au budget | Précision au budget | ROC-AUC |
|---|---|---|---|---|---|
| Règles métier | 0.304 | [0.223 ; 0.392] | 37.9% | 10.2% | 0.571 |
| Régression logistique | 0.858 | [0.803 ; 0.903] | 93.8% | 25.2% | 0.986 |
| Forêt aléatoire | 0.905 | [0.862 ; 0.944] | 92.4% | 24.8% | 0.986 |
| Gradient boosting | 0.880 | [0.833 ; 0.917] | 91.7% | 24.6% | 0.987 |
| Isolation Forest (anomalies) | 0.157 | [0.117 ; 0.209] | 52.4% | 14.1% | 0.940 |

## Calibration (modèle retenu, test)

| | Score de Brier | Erreur de calibration (ECE) |
|---|---|---|
| Avant | 0.00063 | 0.00451 |
| Après (Platt) | 0.00046 | 0.00052 |

## Décision et coût (test)

Coût = montant + 25 $ par fraude manquée, 6 $ par alerte examinée.

| Politique | Coût total | Alertes/jour | Rappel |
|---|---|---|---|
| Ne rien faire | 19 509 $ | 0.0 | 0.0% |
| Règles, au budget d'alertes | 11 387 $ | 20.0 | 37.9% |
| Modèle, au budget d'alertes | 4 657 $ | 20.0 | 92.4% |
| Modèle, seuil de coût (validation) | 2 922 $ | 7.6 | 89.7% |
| Modèle, perte attendue > coût de revue | 4 212 $ | 15.5 | 89.7% |

## Rappel par type de fraude (au budget)

| Scénario | Cas | Modèle | Règles |
|---|---|---|---|
| carte_volee_etranger | 27 | 100.0% | 3.7% |
| fraude_discrete | 22 | 50.0% | 4.5% |
| prise_de_controle | 13 | 100.0% | 76.9% |
| test_de_carte | 83 | 100.0% | 51.8% |

## Variables les plus utiles (permutation, baisse de PR-AUC)

- `distance_from_home_km` : 0.167
- `new_device` : 0.079
- `amount` : 0.016
- `speed_kmh` : 0.012
- `minutes_since_previous` : 0.010
- `hour` : 0.008

## Dérive (PSI, entraînement → test)

| Variable | PSI | État |
|---|---|---|
| is_online | 0.176 | surveillance |
| score | 0.160 | surveillance |
| distance_from_home_km | 0.147 | surveillance |
| new_merchant | 0.124 | surveillance |
| speed_kmh | 0.105 | surveillance |
| new_device | 0.038 | stable |
