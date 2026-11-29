# AUSSI 4 — un orchestrateur neurosymbolique en langage naturel

**Université du Québec à Chicoutimi · 8IAR878 – Intelligence artificielle agentique · Projet final**
**Équipe :** Doriane Sidibé · Germain Kanyinda Kalonji · Astride Melvin Fokam Ninyim · Lionnel Cedric Nana Leunkeu
**Professeur :** Kévin Bouchard · **Remise :** décembre 2026

---

## 1. Objectif

Les TP1 et TP2 ont produit deux moteurs génériques : `SEARCH(problem, strategy, mode)` (BFS, UCS, Greedy, A*) et
des agents de décision (Minimax alpha-bêta à approfondissement itératif, MCTS). Le projet final suit la suggestion
de l'énoncé, « compléter AUSSI » : l'utilisateur formule une demande **en français**, et AUSSI choisit le module,
prépare les données, exécute le traitement et présente le résultat de façon compréhensible. Il gère aussi les
demandes ambiguës, les informations manquantes et les erreurs.

Nous avons traité les **quatre pistes facultatives**, en privilégiant la qualité de leur intégration à leur nombre :
Excel, nouveaux problèmes et jeux, apprentissage par renforcement, mémoire utilisateur. Nous y avons ajouté un
module **RAG** et une couche d'exploitation : audit, métriques, garde-fous, tests, intégration continue et Docker.

## 2. Architecture

![Architecture d'ensemble d'AUSSI](docs/figures/architecture_aussi.png)

*Figure 1. Architecture d'ensemble (schéma Excalidraw, modifiable : `docs/figures/architecture_aussi.excalidraw`).*

Le code de l'agent (`aussi/agent/`, environ 3 000 lignes) ne modifie aucun algorithme des TP. Les moteurs restent
génériques et l'orchestrateur n'est qu'un **client** de leurs API JSON.

### 2.1 Pourquoi une architecture neurosymbolique ?

| Composante | Points forts | Points faibles |
|---|---|---|
| **Neuronale** (MLP à deux têtes, `nlu_neural.py`) | généralise aux fautes, synonymes et tournures inédites | ne garantit rien, ne voit pas le contexte, se trompe avec assurance hors distribution |
| **Symbolique** (règles, lexique, `nlu_rules.py`) | exacte, explicable, connaît le contexte et le domaine | fragile hors de son lexique |
| **Validation** (`tools.validate`) | vérifie chaque appel avant exécution | — |

L'**arbitre** (`neurosym.py`) procède en quatre étapes :

1. Il calcule un score pour chaque paire *(intention, domaine)* **compatible**. Par exemple, l'outil
   `rl_entrainer` n'admet que Tic-Tac-Toe et Nim. Le score fusionne les deux composantes :
   `0,55·règles + 0,45·MLP`, avec un bonus quand elles sont d'accord.
2. Il exploite la **cohérence interne du réseau**. Si la tête *intention* prédit « résoudre » alors que la tête
   *domaine* prédit « aucun », cette contradiction logique signale une phrase hors distribution : le réseau est
   alors écarté. C'est ce mécanisme qui fait refuser poliment « quel temps fera-t-il demain ? » au lieu de lancer
   une recherche.
3. Si la confiance est faible (< 0,42) ou l'écart avec le deuxième candidat trop petit (< 0,10), AUSSI **pose une
   question** avec des boutons, ou consulte un LLM qui ne peut **choisir que dans une liste fermée**.
4. Les paramètres sont toujours extraits symboliquement puis **validés** : villes existantes (correction des fautes
   par distance d'édition), préréglages, heuristiques du bon problème, coups légaux, permutation valide du taquin,
   fichier présent dans le bac à sable…

Une combinaison incohérente n'est donc **jamais exécutée** : elle est réparée, ou transformée en question.

![Arbitre neurosymbolique](docs/figures/arbitre_neurosymbolique.png)

*Figure 2. Décision de l'arbitre neurosymbolique (`docs/figures/arbitre_neurosymbolique.excalidraw`).*

### 2.2 Gestion du dialogue

- **Informations manquantes** (*slot filling*). « Je veux aller à Gaspé » → « D'où pars-tu ? » avec des boutons ;
  la réponse « Québec » complète l'appel, qui est revalidé.
- **Ambiguïté** : choix entre les 2 ou 3 interprétations les plus probables.
- **Contexte de conversation** : « et avec BFS ? », « en Tree-Search », « et vers Gaspé ? », « exporte ça », ou un
  simple « 4 » pendant une partie.
- **Plans en plusieurs étapes** : « résous le taquin difficile **puis** exporte ça dans Excel ».
- **Erreurs** :
  - un Tree-Search arrêté par une limite est relancé automatiquement en Graph-Search ;
  - BFS ou UCS saturés sont relancés avec A*, sauf si l'utilisateur a demandé cette stratégie explicitement ;
  - un coup illégal est refusé, et la liste des coups légaux est proposée ;
  - toute exception est capturée et journalisée.
![Déroulé d'une conversation](docs/figures/conversation_clarification.png)

*Figure 3. Information manquante puis suivi de contexte (`docs/figures/conversation_clarification.excalidraw`).*

- **Hors domaine** : AUSSI tente d'abord le RAG, puis refuse poliment s'il ne trouve rien de fiable.
- **Ergonomie** : interface d'application complète (navigation, historique des conversations, profil, fenêtre Fichiers). Le mode
  d'emploi, les exemples par module, l'état des composantes et les fichiers disponibles sont regroupés dans une
  page d'aide dédiée (`/aide`). Les détails techniques d'une réponse ne s'affichent qu'à la demande
  (lien « raisonnement »).

### 2.3 Modules ajoutés

| Piste | Réalisation |
|---|---|
| 1. Excel (`excel_tools.py`) | Lire et profiler un classeur. Somme, moyenne, médiane, minimum ou maximum, éventuellement par groupe. Colonne calculée par un **analyseur d'expressions sûr** (arbre syntaxique, pas d'`eval`). **Itinéraires A* pour chaque ligne d'un classeur de livraisons.** Export mis en forme avec graphique. Bac à sable de fichiers, source jamais écrasée. |
| 2. Nouveaux problèmes | **Tours de Hanoï** (n disques, 3 à 5 tiges) avec trois heuristiques : `hors_cible` (consistante), `plus_grand_mal_place` (admissible **mais non consistante**, un contre-exemple pédagogique réel) et `distance_exacte` (h = h\*, A* ne développe que les 63 nœuds du chemin pour 6 disques). **Othello** (4×4 à 8×8, passes, retournements multiples) avec une évaluation positionnelle et de mobilité. Minimax et MCTS l'ont joué **sans modification**. |
| 3. Apprentissage par renforcement (`core/rl.py`) | Q-learning tabulaire **générique** (contrat `Game`), en auto-apprentissage, avec mise à jour négamax `r − γ·max Q(s′)` et ε décroissant de 1 à 0,05. Récompense : +1, 0 ou −1 en fin de partie. Nouvel agent `qlearning` utilisable partout. |
| 4. Mémoire (`memory.py`) | JSON par utilisateur, écriture atomique protégée par un verrou. Profil (nom), préférences (stratégie, mode, agent, ville…) **utilisées comme valeurs par défaut**, faits libres indexés par le RAG, statistiques et historique. |
| Bonus : RAG (`rag.py`) | BM25 sur 78 passages (notes de cours, rapports des TP, README). Réponse **extractive avec citations [n]**. Seuil de pertinence : « je préfère ne pas inventer ». Mode génératif ancré si un LLM est configuré. |

### 2.4 Exploitation (« niveau entreprise »)

- **Liste blanche** de 19 outils décrits en JSON Schema, réutilisables tels quels par un LLM (`GET /api/agent/tools`).
- **Confirmation humaine** pour les actions destructives, comme effacer la mémoire.
- **Journal d'audit JSONL** : identifiant de trace, intention, outil, arguments, source de la décision, confiance,
  latence par étape. Le **panneau d'observabilité** affiche la latence p50/p95 et les taux de succès, de
  clarification et de récupération.
- **Dégradation contrôlée** : sans numpy, l'agent fonctionne avec les règles seules ; sans openpyxl, sans Excel ;
  sans LLM, il reste complet.
- **Robustesse** : les 80 tests passent avec **et** sans les dépendances optionnelles. La CI GitHub Actions couvre
  2 versions de Python × 2 jeux de dépendances.
- **Déploiement** : Dockerfile avec utilisateur non privilégié, point de santé `/api/health` et modèle
  pré-entraîné dans l'image.

## 3. Méthodologie

1. **Lecture des contrats des TP.** `Problem` et `Game` permettaient d'ajouter Hanoï, Othello et le Q-learning
   sans toucher aux moteurs.
2. **Outils d'abord** : registre, schémas, validation, puis orchestrateur, puis interfaces.
3. **Développement guidé par l'évaluation.** Un jeu de **83 demandes écrites à la main** (*dev*) a servi à
   corriger les vrais défauts : sens « en partant de », fautes de frappe sur les villes, synonymes, cohérence
   des têtes du réseau.
4. **Mesure honnête.** Un second jeu de **40 demandes rédigées après la mise au point** (*test*) n'a jamais servi
   à corriger quoi que ce soit.
5. **Tests unitaires et de bout en bout** à chaque étape (80 tests).

## 4. Résultats

### 4.1 Compréhension : étude d'ablation (`python -m aussi evaluer`)

| Jeu | Configuration | Correctes | Clarifications | **Erronées** | Suivis de contexte |
|---|---|---|---|---|---|
| dev (83) | Règles seules | 95,2 % | 1,2 % | 3,6 % | 5/5 |
| dev (83) | MLP seul | 84,3 % | 9,6 % | 6,0 % | 0/5 |
| dev (83) | **Neurosymbolique** | **100 %** | 0 % | **0 %** | **5/5** |
| **test (40)** | Règles seules | 80,0 % | 7,5 % | 12,5 % | 5/5 |
| **test (40)** | MLP seul | 80,0 % | 12,5 % | 7,5 % | 0/5 |
| **test (40)** | **Neurosymbolique** | **87,5 %** | 5,0 % | **7,5 %** | **5/5** |

![Ablation](resultats/projet/figures/ablation.png)

**Analyse.**

- Sur le jeu de **test**, la fusion est la meilleure configuration : +7,5 points de décisions correctes par rapport
  à chaque composante seule.
- Elle **divise par 1,7 le taux d'erreur des règles** (12,5 % → 7,5 %).
- Elle est la seule à gérer **à la fois** les reformulations inédites (grâce au réseau) et le contexte de
  conversation (grâce aux règles) : le MLP seul obtient 0/5 en suivi de contexte.
- L'écart entre dev (100 %) et test (87,5 %) mesure le **surapprentissage du lexique**. Nous le rapportons tel quel
  plutôt que de corriger les règles sur le jeu de test.
- Les 3 erreurs restantes en test sont analysées dans `resultats/projet/evaluation_test.csv` :
  - « un puissance 4 contre MCTS » est compris comme un match IA contre IA ;
  - « c'est toi qui commences » n'est pas reconnu ;
  - « traduis bonjour » est pris pour une salutation.

### 4.2 Apprentissage par renforcement

![Courbes Q-learning](resultats/projet/figures/rl_courbes.png)

- **Tic-Tac-Toe** : 60 000 parties en 4,5 s ; 4 519 états appris. Contre un joueur aléatoire (400 parties), les
  défaites passent de **38 % à 0 %**. Contre Minimax parfait, l'agent fait **nulle** en premier comme en second,
  ce qui est la valeur théorique du jeu.
- **Nim (3 4 5)** : 20 000 parties en 0,9 s, aucune défaite contre l'aléatoire. Un test vérifie que le coup appris
  laisse un **XOR nul** : l'agent a redécouvert la théorie de Bouton sans qu'on la lui donne.

### 4.3 Nouveaux problèmes

Hanoï à 6 disques, coût optimal 63 dans tous les cas :

| Heuristique | Nœuds développés |
|---|---|
| `zero` | 686 |
| `hors_cible` | 569 |
| `plus_grand_mal_place` | 319 |
| `distance_exacte` | **63** |

L'outil `check` confirme les propriétés annoncées. `plus_grand_mal_place` est non consistante (h chute de 16 à 8
sur un arc de coût 1) mais admissible, et la réouverture d'états du TP1 conserve l'optimalité.

### 4.4 Performance

Latence médiane de bout en bout : **19 ms** sur le scénario de démonstration (17 demandes, `latences.csv`).
La compréhension prend environ 5 à 15 ms. Les seules opérations longues sont celles qu'on demande explicitement :
une comparaison de 8 configurations ou 1 s de réflexion de Minimax.

Un LLM local (qwen2.5 3B sur CPU) a été essayé comme routeur principal : **environ 30 s par requête** et
l'outil choisi était faux. Ce constat justifie qu'il reste **optionnel**, consulté seulement en cas d'ambiguïté
et toujours contraint.

## 5. Captures d'écran

| | |
|---|---|
| ![](docs/captures/01_accueil.png) Accueil : navigation, historique, profil, fonctionnalités | ![](docs/captures/03_trace.png) Trace : MLP, règles et arbitre |
| ![](docs/captures/04_puissance4.png) Partie de Puissance 4 (valeurs Minimax) | ![](docs/captures/09_clarification.png) Information manquante, puis ville inconnue |
| ![](docs/captures/05_comparaison.png) Comparaison puis export Excel (plan en 2 étapes) | ![](docs/captures/07_excel.png) Itinéraires A* d'un classeur |
| ![](docs/captures/08_rag.png) RAG avec citations | ![](docs/captures/11_observabilite.png) Observabilité et audit |

## 6. Travail réalisé par membre

*Proposition de répartition, à ajuster par l'équipe avant la remise.*

| Membre | Contribution principale |
|---|---|
| Astride Melvin Fokam Ninyim | Architecture neurosymbolique (arbitre, MLP, règles), orchestrateur, interface web |
| Doriane Sidibé | Module Excel, mémoire utilisateur, jeux d'évaluation (dev et test) |
| Germain Kanyinda Kalonji | Othello, Q-learning, expériences et figures |
| Lionnel Cedric Nana Leunkeu | Tours de Hanoï, RAG et base de connaissances, tests, CI et Docker |

## 7. Bilan

**Ce qui fonctionne.**
- Un seul point d'entrée en langage naturel couvre tous les acquis du cours : recherche, jeux, apprentissage,
  connaissances.
- Les décisions de l'agent sont **explicables** (trace, preuves, confiance) et **sûres** : validation avant toute
  action, confirmation des actions destructives, audit.
- L'ablation montre quantitativement l'apport de la combinaison neuronal + symbolique.

**Limites.**
- Le lexique symbolique demande de la maintenance, comme le montre l'écart dev/test.
- Le MLP est entraîné sur des phrases synthétiques.
- Le Q-learning tabulaire ne passe pas à l'échelle du Puissance 4 (environ 4·10¹² positions).

**Pistes.**
- Réentraîner le MLP sur les requêtes journalisées : l'audit fournit les données.
- Remplacer la table Q par un réseau (DQN), ou combiner apprentissage et MCTS (style AlphaZero).
- Ajouter une recherche dense (plongements) au RAG.

## Reproduire

```bash
pip install -r requirements.txt        # optionnel : numpy, openpyxl, matplotlib
python3 -m aussi                       # assistant web → http://127.0.0.1:8000
python3 -m aussi chat --trace          # assistant dans le terminal
python3 -m aussi experiences-projet    # évaluation + RL + figures → resultats/projet/
python3 -m unittest discover tests     # 80 tests
```
