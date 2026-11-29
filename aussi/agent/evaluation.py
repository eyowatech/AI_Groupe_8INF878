"""Évaluation de l'orchestrateur : jeu de test écrit À LA MAIN + étude d'ablation.

Les ~100 demandes ci-dessous n'ont PAS servi à construire les gabarits
d'entraînement du MLP : reformulations libres, fautes de frappe, langage
familier, demandes ambiguës, informations manquantes, hors domaine.

Pour chaque demande on attend soit (intention, domaine, arguments clés),
soit une CLARIFICATION (« ? »). Une décision est classée :
  * correcte      : bon outil ET bons arguments (ou clarification attendue) ;
  * clarification : l'agent a demandé une précision alors qu'il aurait pu agir
                    (coût : un tour de plus, mais AUCUNE action erronée) ;
  * erronée       : mauvais outil ou mauvais arguments exécutés (le pire cas).

Configurations comparées (ablation) :
  regles          composante symbolique seule ;
  neuronal        MLP seul pour l'intention (arguments toujours extraits symboliquement) ;
  neurosymbolique fusion sous contraintes + validation (AUSSI) ;
  + llm           (optionnel, --llm) arbitrage par un LLM en cas d'ambiguïté.

Sortie : resultats/projet/evaluation.csv, ablation.csv, RESULTATS_PROJET.md
"""

from __future__ import annotations

import csv
import statistics
import time
from pathlib import Path

from . import neurosym
from .memory import UserMemory
from .orchestrator import Session
from .tools import Invalid, NeedInfo, validate

C = "?"   # clarification attendue

# (message, intention attendue | "?", domaine attendu, {arguments attendus}, contexte)
CASES: list[tuple] = [
    # --- navigation : reformulations, fautes, ordre inversé
    ("Je pars de Rimouski, je dois être à Québec ce soir, par où je passe ?", "resoudre", "navigation", {"params.start": "Rimouski", "params.goal": "Québec"}),
    ("chemin optimal entre Gatineau et Sherbrooke stp", "resoudre", "navigation", {"params.start": "Gatineau", "params.goal": "Sherbrooke"}),
    ("comment je me rends a montreal en partant de chicoutimi", "resoudre", "navigation", {"params.start": "Chicoutimi", "params.goal": "Montréal"}),
    ("trajet jonquiere trois-rivieres avec le cout uniforme", "resoudre", "navigation", {"params.start": "Jonquière", "params.goal": "Trois-Rivières", "strategy": "ucs"}),
    ("Itinérère de Matanne à Gaspé", "resoudre", "navigation", {"params.start": "Matane", "params.goal": "Gaspé"}),
    ("pour aller à Tadoussac depuis Alma ?", "resoudre", "navigation", {"params.start": "Alma", "params.goal": "Tadoussac"}),
    ("Combien de kilomètres séparent Québec de Rouyn-Noranda ?", "resoudre", "navigation", {"params.start": "Québec", "params.goal": "Rouyn-Noranda"}),
    ("route la plus courte Baie-Comeau Rimouski en BFS", "resoudre", "navigation", {"params.start": "Baie-Comeau", "params.goal": "Rimouski", "strategy": "bfs"}),
    ("je veux aller à Sherbrooke", C, "navigation", {}),
    ("itinéraire vers Toronto depuis Montréal", C, "navigation", {}),
    ("route de Montréal aux Îles-de-la-Madeleine", "resoudre", "navigation", {"params.goal": "Îles-de-la-Madeleine"}),
    # --- labyrinthe
    ("sors-moi de ce labyrinthe complexe avec a etoile", "resoudre", "labyrinthe", {"params.preset": "complexe", "strategy": "astar"}),
    ("labyrinthe avec des portails en largeur d'abord", "resoudre", "labyrinthe", {"params.preset": "portails", "strategy": "bfs"}),
    ("le labyrinthe sans solution, tu peux le résoudre ?", "resoudre", "labyrinthe", {"params.preset": "sans_solution"}),
    ("trouve la sortie du dédale pondéré", "resoudre", "labyrinthe", {"params.preset": "pondere"}),
    ("labyrinthe en tree search avec glouton", "resoudre", "labyrinthe", {"mode": "tree", "strategy": "greedy"}),
    # --- taquin
    ("remets ce taquin en ordre : 8 6 7 2 5 4 3 0 1", "resoudre", "npuzzle", {"params.tiles": "8 6 7 2 5 4 3 0 1"}),
    ("le 15-puzzle facile svp", "resoudre", "npuzzle", {"params.preset": "15_facile"}),
    ("taquin difficile, heuristique des tuiles mal placées", "resoudre", "npuzzle", {"params.preset": "difficile", "heuristic": "mal_placees"}),
    ("est-ce que tu peux faire le puzzle insoluble ?", "resoudre", "npuzzle", {"params.preset": "insoluble"}),
    ("taquin 1 2 3 4 5 6 7 8 8", C, "npuzzle", {}),
    # --- arithmétique
    ("je dois faire 24 avec 4 7 8 8", "resoudre", "arithmetique", {"params.numbers": "4 7 8 8", "params.target": 24}),
    ("avec 1 3 4 6 on peut obtenir 24 ?", "resoudre", "arithmetique", {"params.numbers": "1 3 4 6", "params.target": 24}),
    ("le compte est bon : 25 50 75 100 3 6, cible 952", "resoudre", "arithmetique", {"params.numbers": "25 50 75 100 3 6", "params.target": 952}),
    ("jeu du 24", C, "arithmetique", {}),
    # --- équations
    ("3x + 4 = 19", "resoudre", "equation", {"params.equation": "3x + 4 = 19"}),
    ("aide moi à isoler x dans 7x - 2 = 3x + 10", "resoudre", "equation", {"params.equation": "7x - 2 = 3x + 10"}),
    ("x/4 - 1 = 2, combien vaut x ?", "resoudre", "equation", {"params.equation": "x/4 - 1 = 2"}),
    ("résous l'équation", C, "equation", {}),
    # --- Hanoï
    ("tour de hanoi avec 6 disques", "resoudre", "hanoi", {"params.disks": 6}),
    ("Hanoï : quatre disques, quatre tiges", "resoudre", "hanoi", {"params.disks": 4, "params.pegs": 4}),
    ("deplace les disques de hanoi en ucs", "resoudre", "hanoi", {"strategy": "ucs"}),
    # --- comparer / vérifier
    ("quelle méthode de recherche est la plus efficace sur le taquin moyen ?", "comparer", "npuzzle", {"params.preset": "moyen"}),
    ("compare tout sur le labyrinthe moyen", "comparer", "labyrinthe", {"params.preset": "moyen"}),
    ("benchmark des algos pour hanoi", "comparer", "hanoi", {}),
    ("vol_oiseau_x2 surestime-t-elle les distances ?", "verifier_heuristique", "navigation", {"heuristic": "vol_oiseau_x2"}),
    ("la distance de manhattan est-elle admissible pour le taquin ?", "verifier_heuristique", "npuzzle", {"heuristic": "manhattan"}),
    ("verifie que plus_grand_mal_place est consistante", "verifier_heuristique", "hanoi", {"heuristic": "plus_grand_mal_place"}),
    ("manhattan_naif est-elle admissible avec les portails ?", "verifier_heuristique", "labyrinthe", {"heuristic": "manhattan_naif"}),
    # --- jeux
    ("on se fait un morpion ?", "partie_demarrer", "tictactoe", {}),
    ("partie de puissance 4, mode difficile", "partie_demarrer", "puissance4", {"agent": "minimax:temps=1.5"}),
    ("je veux t'affronter à othello", "partie_demarrer", "othello", {}),
    ("une partie de nim avec les tas 2 5 7", "partie_demarrer", "nim", {"params.piles": "2 5 7"}),
    ("joue au morpion contre moi avec le q-learning", "partie_demarrer", "tictactoe", {"agent": "qlearning"}),
    ("au puissance 4 après 4 4 3 3, je joue quoi ?", "jeu_conseil", "puissance4", {"moves": ["4", "4", "3", "3"]}),
    ("meilleur coup au morpion apres 5 1", "jeu_conseil", "tictactoe", {"moves": ["5", "1"]}),
    ("mcts contre minimax au puissance 4, qui gagne ?", "jeu_match", "puissance4", {}),
    ("fais s'affronter l'aléatoire et minimax au morpion", "jeu_match", "tictactoe", {}),
    ("organise 8 parties entre minimax et mcts à othello", "jeu_tournoi", "othello", {"n": 8}),
    ("tournoi de nim", "jeu_tournoi", "nim", {}),
    ("joue", C, None, {}),
    # --- apprentissage
    ("apprends le morpion tout seul par renforcement", "rl_entrainer", "tictactoe", {}),
    ("lance 20000 parties d'entraînement q-learning au nim", "rl_entrainer", "nim", {"episodes": 20000}),
    ("entraine le q-learning au puissance 4", C, "puissance4", {}),
    # --- Excel
    ("ouvre le classeur ventes", "excel_lire", "excel", {"fichier": "ventes.xlsx"}),
    ("quelles colonnes y a-t-il dans livraisons.xlsx ?", "excel_lire", "excel", {"fichier": "livraisons.xlsx"}),
    ("moyenne du prix dans ventes.xlsx", "excel_calculer", "excel", {"operation": "moyenne", "colonne": "Prix"}),
    ("total des quantités vendues par produit dans ventes.xlsx", "excel_calculer", "excel", {"operation": "somme", "colonne": "Quantité", "par": "Produit"}),
    ("combien de colis au maximum dans livraisons.xlsx", "excel_calculer", "excel", {"operation": "max", "colonne": "Colis"}),
    ("ajoute une colonne Revenu = Prix * Quantité dans ventes.xlsx", "excel_colonne", "excel", {"nom": "Revenu", "expression": "Prix * Quantité"}),
    ("remplis les distances de chaque livraison du fichier livraisons.xlsx", "excel_itineraires", "excel", {"fichier": "livraisons.xlsx"}),
    ("planifie les trajets du classeur livraisons", "excel_itineraires", "excel", {"fichier": "livraisons.xlsx"}),
    ("calcule la somme dans inventaire.xlsx", C, "excel", {}),
    # --- connaissances
    ("c'est quoi la différence entre UCS et A* ?", "connaissances", None, {}),
    ("pourquoi l'élagage alpha-bêta ne change pas le résultat de minimax", "connaissances", None, {}),
    ("explique moi la formule UCB1", "connaissances", None, {}),
    ("à quoi sert une table Q ?", "connaissances", None, {}),
    ("qu'est-ce qu'une heuristique consistante", "connaissances", None, {}),
    ("comment AUSSI évite les hallucinations ?", "connaissances", None, {}),
    ("c koi le graph search", "connaissances", None, {}),
    # --- mémoire
    ("moi c'est Doriane, appelle-moi comme ça", "memoire_retenir", None, {"nom": "Doriane"}),
    ("je vis à Rimouski", "memoire_retenir", None, {"ville": "Rimouski"}),
    ("utilise toujours A* par défaut", "memoire_retenir", None, {"strategie": "astar"}),
    ("je préfère affronter MCTS", "memoire_retenir", None, {"agent": "mcts"}),
    ("tu te souviens de mes préférences ?", "memoire_consulter", None, {}),
    ("efface tout ce que tu sais sur moi", "memoire_oublier", None, {}),
    # --- divers
    ("qu'est-ce que tu sais faire au juste ?", "aide", None, {}),
    ("salut !", "salutation", None, {}),
    ("merci beaucoup", "salutation", None, {}),
    ("quel temps fera-t-il à Chicoutimi demain ?", "hors_domaine", None, {}),
    ("écris-moi une chanson", "hors_domaine", None, {}),
    ("achète des actions Tesla", "hors_domaine", None, {}),
    ("donne moi le score du canadien hier soir", "hors_domaine", None, {}),
]

# Jeu de TEST final : écrit après la mise au point, jamais utilisé pour corriger les règles.
CASES_TEST: list[tuple] = [
    ("Quel est le trajet le plus court pour aller de Sherbrooke à Baie-Saint-Paul ?", "resoudre", "navigation", {"params.start": "Sherbrooke", "params.goal": "Baie-Saint-Paul"}),
    ("de val d'or a montreal svp", "resoudre", "navigation", {"params.start": "Val-d'Or", "params.goal": "Montréal"}),
    ("je quitte Gaspé demain matin direction Québec, quel chemin ?", "resoudre", "navigation", {"params.start": "Gaspé", "params.goal": "Québec"}),
    ("chicoutimi -> la malbaie en dijkstra", "resoudre", "navigation", {"params.start": "Chicoutimi", "params.goal": "La Malbaie", "strategy": "ucs"}),
    ("je veux partir de Matane", C, "navigation", {}),
    ("résous le labyrinthe diagonal", "resoudre", "labyrinthe", {"params.preset": "diagonal"}),
    ("petit labyrinthe simple en profondeur d'abord", "resoudre", "labyrinthe", {"params.preset": "simple", "strategy": "dfs"}),
    ("taquin : 1 2 3 4 5 6 0 7 8", "resoudre", "npuzzle", {"params.tiles": "1 2 3 4 5 6 0 7 8"}),
    ("résous le taquin 4x4 difficile avec les conflits linéaires", "resoudre", "npuzzle", {"params.preset": "15_difficile", "heuristic": "conflits_lineaires"}),
    ("trouve 24 avec 2 2 6 6", "resoudre", "arithmetique", {"params.numbers": "2 2 6 6", "params.target": 24}),
    ("combine 5 5 5 1 pour arriver à 24", "resoudre", "arithmetique", {"params.numbers": "5 5 5 1", "params.target": 24}),
    ("2x + 3 = 2x + 5", "resoudre", "equation", {"params.equation": "2x + 3 = 2x + 5"}),
    ("quelle est la valeur de x si 4x - 8 = 2x ?", "resoudre", "equation", {"params.equation": "4x - 8 = 2x"}),
    ("Hanoï à 3 disques en largeur", "resoudre", "hanoi", {"params.disks": 3, "strategy": "bfs"}),
    ("compare les algorithmes sur le jeu du 24", "comparer", "arithmetique", {}),
    ("compare les stratégies sur le labyrinthe à portails", "comparer", "labyrinthe", {"params.preset": "portails"}),
    ("l'heuristique longitude est-elle consistante ?", "verifier_heuristique", "navigation", {"heuristic": "longitude"}),
    ("est-ce que conflits_lineaires surestime ?", "verifier_heuristique", "npuzzle", {"heuristic": "conflits_lineaires"}),
    ("lance une partie d'othello, c'est toi qui commences", "partie_demarrer", "othello", {"humain_commence": False}),
    ("j'ai envie d'une partie de tic tac toe facile", "partie_demarrer", "tictactoe", {"agent": "minimax:profondeur=1"}),
    ("un puissance 4 contre MCTS", "partie_demarrer", "puissance4", {}),
    ("au morpion après 1 5 9, que me conseilles-tu ?", "jeu_conseil", "tictactoe", {"moves": ["1", "5", "9"]}),
    ("minimax vs aléatoire à othello", "jeu_match", "othello", {}),
    ("tournoi de 4 parties au morpion entre q-learning et minimax", "jeu_tournoi", "tictactoe", {"n": 4}),
    ("fais apprendre le nim à l'agent par renforcement", "rl_entrainer", "nim", {}),
    ("entraîne-toi au morpion avec 30000 parties", "rl_entrainer", "tictactoe", {"episodes": 30000}),
    ("montre-moi le contenu de ventes.xlsx", "excel_lire", "excel", {"fichier": "ventes.xlsx"}),
    ("quelle est la quantité moyenne par mois dans ventes.xlsx ?", "excel_calculer", "excel", {"operation": "moyenne", "colonne": "Quantité", "par": "Mois"}),
    ("prix minimum dans ventes.xlsx", "excel_calculer", "excel", {"operation": "min", "colonne": "Prix"}),
    ("calcule les itinéraires de livraisons.xlsx", "excel_itineraires", "excel", {"fichier": "livraisons.xlsx"}),
    ("explique l'approfondissement itératif", "connaissances", None, {}),
    ("pourquoi MCTS n'a pas besoin de fonction d'évaluation ?", "connaissances", None, {}),
    ("c'est quoi BM25", "connaissances", None, {}),
    ("retiens que mon examen est le 15 décembre", "memoire_retenir", None, {"fait": "mon examen est le 15 décembre"}),
    ("je préfère le mode tree", "memoire_retenir", None, {"mode": "tree"}),
    ("oublie mes préférences de stratégie", "memoire_oublier", None, {}),
    ("bonjour AUSSI", "salutation", None, {}),
    ("réserve-moi une table au restaurant", "hors_domaine", None, {}),
    ("quelle est la capitale de l'Australie ?", "hors_domaine", None, {}),
    ("traduis bonjour en espagnol", "hors_domaine", None, {}),
]

# Suivis : (contexte préalable, message, intention, arguments)
FOLLOWUPS = [
    (("resoudre", {"problem": "navigation", "params": {"start": "Chicoutimi", "goal": "Québec"}, "strategy": "astar"}),
     "et en largeur d'abord ?", "resoudre", {"strategy": "bfs", "params.start": "Chicoutimi"}),
    (("resoudre", {"problem": "npuzzle", "params": {"preset": "moyen"}, "strategy": "astar"}),
     "même chose en tree search", "resoudre", {"mode": "tree", "params.preset": "moyen"}),
    (("resoudre", {"problem": "npuzzle", "params": {"preset": "moyen"}, "strategy": "astar"}),
     "compare les stratégies", "comparer", {"params.preset": "moyen"}),
    (("resoudre", {"problem": "navigation", "params": {"start": "Alma", "goal": "Québec"}, "strategy": "astar"}),
     "et vers Gaspé ?", "resoudre", {"params.goal": "Gaspé"}),
    (("resoudre", {"problem": "labyrinthe", "params": {"preset": "complexe"}, "strategy": "astar"}),
     "avec l'heuristique octile", "resoudre", {"heuristic": "octile"}),
]


def _get(d, path):
    for part in path.split("."):
        if not isinstance(d, dict) or part not in d:
            return None
        d = d[part]
    return d


def _same(a, b):
    if isinstance(b, (int, float)) and not isinstance(b, bool):
        try:
            return abs(float(a) - float(b)) < 1e-9
        except (TypeError, ValueError):
            return False
    if isinstance(b, list):
        return [str(x) for x in (a or [])] == [str(x) for x in b]
    return str(a).replace(" ", "").lower() == str(b).replace(" ", "").lower()


def decide(message, ctx, use_neural=True, use_rules=True, llm=None):
    """Décision de l'agent SANS exécuter l'outil : (intention|'?', domaine, arguments validés)."""
    it = neurosym.interpret(message, ctx, llm, use_neural, use_rules)
    if it.ambiguous:
        return C, it.domain, {}, it
    if it.intent in ("salutation", "hors_domaine", "aide", "memoire_consulter"):
        return it.intent, it.domain, it.args, it
    try:
        args = validate(it.intent, it.args, ctx)
    except (NeedInfo, Invalid):
        return C, it.domain, it.args, it
    return it.intent, it.domain, args, it


def grade(expected_intent, expected_args, got_intent, got_args):
    if expected_intent == C:
        return "correcte" if got_intent == C else "erronee"
    if got_intent == C:
        return "clarification"
    if got_intent != expected_intent:
        return "erronee"
    for path, v in expected_args.items():
        if not _same(_get(got_args, path), v):
            return "erronee"
    return "correcte"


def _ctx(user="eval"):
    import tempfile
    mem = UserMemory(user, root=Path(tempfile.mkdtemp()))
    return Session("eval", mem)


def run(configs=("regles", "neuronal", "neurosymbolique"), llm=None, out_dir="resultats/projet", verbose=False,
        cases=None, tag="dev"):
    cases = CASES if cases is None else cases
    from . import excel_tools
    if excel_tools.available() and not {"ventes.xlsx", "livraisons.xlsx"} <= set(excel_tools.list_files()):
        excel_tools.create_examples()
    setups = {"regles": dict(use_neural=False, use_rules=True), "neuronal": dict(use_neural=True, use_rules=False),
              "neurosymbolique": dict(use_neural=True, use_rules=True)}
    if llm is not None:
        setups["neurosymbolique+llm"] = dict(use_neural=True, use_rules=True, llm=llm)
        configs = tuple(configs) + ("neurosymbolique+llm",)
    rows, summary = [], []
    for cfg in configs:
        kw = setups[cfg]
        counts = {"correcte": 0, "clarification": 0, "erronee": 0}
        lat = []
        for case in cases:
            msg, ei, ed, ea = case[:4]
            ctx = _ctx()
            t0 = time.perf_counter()
            gi, gd, ga, it = decide(msg, ctx, **kw)
            lat.append((time.perf_counter() - t0) * 1000)
            g = grade(ei, ea, gi, ga)
            counts[g] += 1
            rows.append({"jeu": tag, "config": cfg, "message": msg, "attendu": ei, "obtenu": gi, "domaine_attendu": ed or "",
                         "domaine_obtenu": gd or "", "verdict": g, "source": it.source, "confiance": round(it.confidence, 3),
                         "latence_ms": round(lat[-1], 2)})
            if verbose and g != "correcte":
                print(f"[{cfg}] {g:13s} {msg!r}: attendu {ei} {ea} / obtenu {gi} {ga}")
        fu_ok = 0
        for (last, msg, ei, ea) in FOLLOWUPS:
            ctx = _ctx()
            ctx.last_call = last
            gi, gd, ga, it = decide(msg, ctx, **kw)
            g = grade(ei, ea, gi, ga)
            fu_ok += g == "correcte"
            rows.append({"jeu": tag, "config": cfg, "message": "[suivi] " + msg, "attendu": ei, "obtenu": gi, "domaine_attendu": "",
                         "domaine_obtenu": gd or "", "verdict": g, "source": it.source, "confiance": round(it.confidence, 3),
                         "latence_ms": 0})
            if verbose and g != "correcte":
                print(f"[{cfg}] suivi {g:13s} {msg!r}: attendu {ei} {ea} / obtenu {gi} {ga}")
        n = len(cases)
        summary.append({"jeu": tag, "config": cfg, "cas": n, "correctes": counts["correcte"], "clarifications": counts["clarification"],
                        "erronees": counts["erronee"], "precision": round(counts["correcte"] / n, 3),
                        "taux_erreur": round(counts["erronee"] / n, 3),
                        "surete": round((counts["correcte"] + counts["clarification"]) / n, 3),
                        "suivis_corrects": f"{fu_ok}/{len(FOLLOWUPS)}",
                        "latence_moy_ms": round(statistics.fmean(lat), 2),
                        "latence_p95_ms": round(sorted(lat)[int(0.95 * len(lat)) - 1], 2)})
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"evaluation_{tag}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(out / f"ablation_{tag}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]))
        w.writeheader()
        w.writerows(summary)
    return summary, rows


def main(llm=False, out_dir="resultats/projet", verbose=True):
    from .llm import from_env
    model = from_env() if llm else None
    dev, _ = run(llm=model, out_dir=out_dir, verbose=verbose, cases=CASES, tag="dev")
    test, _ = run(llm=model, out_dir=out_dir, verbose=verbose, cases=CASES_TEST, tag="test")
    summary = dev + test
    with open(Path(out_dir) / "ablation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]))
        w.writeheader()
        w.writerows(summary)
    print()
    cols = list(summary[0])
    print(" | ".join(cols))
    for s in summary:
        print(" | ".join(str(s[c]) for c in cols))
    return summary
