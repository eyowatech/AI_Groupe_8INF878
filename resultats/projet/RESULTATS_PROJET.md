# Résultats du projet final (générés par `python -m aussi experiences-projet`)

## Orchestrateur : ablation

| Jeu | Configuration | Cas | Correctes | Clarifications | Erronées | Précision | Taux d'erreur | Sûreté | Suivis | Latence moy. (ms) |
|---|---|---|---|---|---|---|---|---|---|---|
| dev | regles | 83 | 79 | 1 | 3 | 95.2% | 3.6% | 96.4% | 5/5 | 10.85 |
| dev | neuronal | 83 | 70 | 8 | 5 | 84.3% | 6.0% | 94.0% | 0/5 | 3.05 |
| dev | neurosymbolique | 83 | 83 | 0 | 0 | 100.0% | 0.0% | 100.0% | 5/5 | 9.81 |
| test | regles | 40 | 32 | 3 | 5 | 80.0% | 12.5% | 87.5% | 5/5 | 9.4 |
| test | neuronal | 40 | 32 | 5 | 3 | 80.0% | 7.5% | 92.5% | 0/5 | 3.8 |
| test | neurosymbolique | 40 | 35 | 2 | 3 | 87.5% | 7.5% | 92.5% | 5/5 | 9.85 |

Sûreté = décisions correctes + clarifications (aucune action erronée exécutée).

## MLP d'intentions

396480 paramètres, 2688 exemples synthétiques, précision sur la validation synthétique : {'intention': 1.0, 'domaine': 1.0}, entraînement 144.65 s.

## Q-learning

- morpion : 60000 parties en 4.5 s, 4519 états ; début {'episode': 0, 'victoires': 231, 'nulles': 16, 'defaites': 153} → fin {'episode': 60000, 'victoires': 360, 'nulles': 40, 'defaites': 0} (sur 400 parties contre l'aléatoire)
- nim : 20000 parties en 0.9 s, 230 états ; début {'episode': 0, 'victoires': 264, 'nulles': 0, 'defaites': 136} → fin {'episode': 19992, 'victoires': 400, 'nulles': 0, 'defaites': 0} (sur 400 parties contre l'aléatoire)

## Latence de bout en bout

| Demande | Outil | Statut | Latence (ms) |
|---|---|---|---|
| Trouve le chemin le plus court de Chicoutimi à Gaspé | resoudre | ok | 19.2 |
| et avec BFS ? | resoudre | ok | 7.7 |
| Compare les stratégies sur le taquin moyen | comparer | ok | 15439.2 |
| Exporte ça dans Excel | excel_exporter | ok | 21.7 |
| Résous 5x - 7 = 2x + 8 | resoudre | ok | 7.7 |
| Avec 3 3 8 8 fais 24 | resoudre | ok | 14.9 |
| Tours de Hanoï à 7 disques | resoudre | ok | 39.4 |
| L'heuristique vol_oiseau_x2 est-elle admissible ? | verifier_heuristique | ok | 13.1 |
| Joue au morpion contre moi | partie_demarrer | ok | 11.4 |
| 5 | partie_jouer | ok | 53.6 |
| Quel est le meilleur coup au Puissance 4 après 4 4 3 ? | jeu_conseil | ok | 1010.9 |
| Qu'est-ce que l'élagage alpha-bêta ? | connaissances | ok | 48.7 |
| Calcule les itinéraires du fichier livraisons.xlsx | excel_itineraires | ok | 36.0 |
| Somme des quantités par région dans ventes.xlsx | excel_calculer | ok | 50.8 |
| Je préfère la stratégie UCS | memoire_retenir | ok | 11.5 |
| Que sais-tu de moi ? | memoire_consulter | ok | 5.2 |
| Quelle est la météo demain ? | hors_domaine | hors_domaine | 7.1 |

Latence médiane : 19 ms.
