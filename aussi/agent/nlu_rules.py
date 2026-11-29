"""Compréhension SYMBOLIQUE du langage naturel (règles + lexique du domaine).

Deux rôles dans l'architecture neurosymbolique :
  1. proposer des intentions avec un score et des PREUVES lisibles (mots
     déclencheurs) -> fusionnées avec les probabilités du réseau neuronal ;
  2. extraire les paramètres (« slots ») de l'intention retenue : villes,
     équation, nombres, préréglages, stratégie, coups, fichier, colonne...
     Cette extraction est déterministe et explicable : c'est elle qui garantit
     que les arguments transmis aux outils sont exacts.

Elle gère aussi le CONTEXTE (ce que le réseau, qui ne voit qu'une phrase, ne
peut pas faire) : suivis du type « et avec BFS ? », coups pendant une partie,
« exporte ça ».
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import api
from ..problems.navigation import CITIES
from .text import fuzzy, has_any, norm, numbers_in, word_number, clean_num

INTENTS = ["resoudre", "comparer", "verifier_heuristique", "partie_demarrer", "partie_jouer", "jeu_conseil",
           "jeu_match", "jeu_tournoi", "rl_entrainer", "excel_lire", "excel_calculer", "excel_colonne",
           "excel_itineraires", "excel_exporter", "connaissances", "memoire_retenir", "memoire_consulter",
           "memoire_oublier", "aide", "salutation", "hors_domaine"]

PROBLEM_DOMAINS = ["navigation", "labyrinthe", "npuzzle", "arithmetique", "equation", "hanoi"]
GAME_DOMAINS = ["tictactoe", "puissance4", "nim", "othello"]
DOMAINS = PROBLEM_DOMAINS + GAME_DOMAINS + ["excel", "aucun"]

#: contraintes de compatibilité intention -> domaines admis (vérifiées par l'arbitre)
COMPATIBLE = {
    "resoudre": PROBLEM_DOMAINS, "comparer": PROBLEM_DOMAINS, "verifier_heuristique": PROBLEM_DOMAINS,
    "partie_demarrer": GAME_DOMAINS, "partie_jouer": GAME_DOMAINS + ["aucun"], "jeu_conseil": GAME_DOMAINS,
    "jeu_match": GAME_DOMAINS, "jeu_tournoi": GAME_DOMAINS, "rl_entrainer": ["tictactoe", "nim"],
    "excel_lire": ["excel"], "excel_calculer": ["excel"], "excel_colonne": ["excel"],
    "excel_itineraires": ["excel", "navigation"], "excel_exporter": ["excel", "aucun"],
}

DOMAIN_WORDS = {
    "navigation": ["itineraire", "trajet", "route", "routes", "aller de", "aller a", "chemin le plus court entre",
                   "distance entre", "km", "conduire", "rouler", "gps", "google maps", "ville", "villes",
                   "vol_oiseau", "vol_oiseau_x2", "vol d'oiseau", "vol d oiseau", "longitude"],
    "labyrinthe": ["labyrinthe", "labyrinthes", "dedale", "maze", "grille", "octile", "euclidienne", "manhattan_naif"],
    "npuzzle": ["taquin", "puzzle", "8-puzzle", "15-puzzle", "n-puzzle", "tuiles", "8 puzzle", "15 puzzle",
                "mal_placees", "mal placees", "conflits_lineaires", "conflits lineaires"],
    "arithmetique": ["compte est bon", "jeu du 24", "faire 24", "fais 24", "obtenir 24", "24 avec",
                     "arithmetique", "operations", "cible", "ecart_cible", "operations_restantes"],
    "equation": ["equation", "equations", "inconnue", "resous x", "trouve x", "isoler x", "defauts_div2"],
    "hanoi": ["hanoi", "tours de hanoi", "tour de hanoi", "disques", "tiges", "hors_cible", "plus_grand_mal_place",
              "distance_exacte"],
    "tictactoe": ["morpion", "tic tac toe", "tic-tac-toe", "tictactoe", "oxo"],
    "puissance4": ["puissance 4", "puissance quatre", "puissance4", "connect 4", "connect four", "p4"],
    "nim": ["nim", "allumettes", "batonnets"],
    "othello": ["othello", "reversi"],
    "excel": ["excel", "xlsx", "classeur", "tableur", "feuille de calcul", "fichier", "colonne", "tableau"],
}

INTENT_WORDS = {
    "resoudre": (["resous", "resoudre", "resoud", "resolution", "trouve", "trouver", "calcule", "chemin",
                  "itineraire", "plus court", "solution", "solutionne", "comment aller", "va de", "aller de",
                  "fais", "obtenir", "atteindre", "deplace", "combien de coups", "x ="], 1.0),
    "comparer": (["compare", "comparer", "comparaison", "comparatif", "quelle strategie", "meilleure strategie",
                  "toutes les strategies", "benchmark", "les strategies", "laquelle est la plus", "quelle methode", "plus efficace",
                  "quel algorithme", "quel algo", "algos", "compare tout", "le plus rapide des"], 1.6),
    "verifier_heuristique": (["admissible", "consistante", "monotone", "verifie l'heuristique",
                              "verifier l'heuristique", "heuristique est", "heuristique valide",
                              "surestime"], 1.7),
    "partie_demarrer": (["joue contre moi", "jouer contre", "jouons", "on joue", "une partie", "nouvelle partie",
                         "faisons une partie", "je veux jouer", "defie", "affronte moi", "joue avec moi",
                         "jouer au", "jouer a", "joue au", "joue a", "partie de", "t'affronter", "t affronter",
                         "affronter", "on se fait", "se faire un", "se fait un"], 1.3),
    "jeu_conseil": (["meilleur coup", "quel coup", "que jouer", "que dois-je jouer", "conseil", "conseille",
                     "suggere", "quoi jouer", "coup a jouer", "aide moi a jouer", "position apres", "apres les coups",
                     "je joue quoi", "joue quoi", "je dois jouer", "dois-je jouer"], 1.7),
    "jeu_match": (["contre mcts", "contre minimax", "contre q-learning", "contre l'aleatoire", "fais jouer",
                   "match entre", "affrontement", "duel", "face a face", "versus", " vs "], 1.4),
    "jeu_tournoi": (["tournoi", "serie de parties", "plusieurs parties", "parties entre"], 2.0),
    "rl_entrainer": (["entraine", "entrainer", "entrainement", "apprends", "apprentissage", "renforcement",
                      "self-play", "auto-apprentissage", "q-learning", "qlearning", "courbe d'apprentissage"], 1.4),
    "excel_lire": (["que contient", "ouvre", "lis le", "lire le", "affiche le fichier", "apercu", "contenu du",
                    "colonnes du", "resume le fichier", "decris le fichier", "quelles colonnes", "y a-t-il dans",
                    "montre le fichier", "montre moi le fichier"], 1.2),
    "excel_calculer": (["somme", "moyenne", "total", "maximum", "minimum", "max", "min", "mediane",
                        "ecart type", "combien de lignes", "additionne"], 1.3),
    "excel_colonne": (["ajoute une colonne", "nouvelle colonne", "ajouter une colonne", "cree une colonne",
                       "colonne calculee"], 2.0),
    "excel_itineraires": (["itineraires du fichier", "itineraires du classeur", "chaque livraison", "chaque ligne",
                           "les livraisons du", "planifie les trajets", "trajets du classeur",
                           "pour chaque trajet", "trajets du fichier", "distances du fichier", "remplis les distances"], 1.8),
    "excel_exporter": (["exporte", "exporter", "export", "sauvegarde dans excel", "enregistre dans excel",
                        "en excel", "dans excel", "vers excel", "telecharger le resultat"], 1.6),
    "connaissances": (["qu'est-ce", "qu est-ce", "c'est quoi", "c est quoi", "explique", "expliquer", "pourquoi",
                       "comment fonctionne", "comment marche", "definition", "definis", "difference entre",
                       "a quoi sert", "quand utiliser", "parle-moi de", "parle moi de", "que veut dire",
                       "qu'appelle-t-on", "en quoi consiste"], 1.3),
    "memoire_retenir": (["je prefere", "retiens", "souviens-toi", "souviens toi", "memorise", "je m'appelle",
                         "je m appelle", "appelle-moi", "appelle moi", "mon nom est", "moi c'est", "moi c est", "j'habite", "j habite", "je vis a",
                         "j'aime", "j aime", "par defaut", "je reside"], 1.8),
    "memoire_consulter": (["que sais-tu de moi", "que sais tu de moi", "ma memoire", "mes preferences",
                           "qu'as-tu retenu", "te souviens", "qui suis-je", "mon profil", "mes statistiques"], 2.0),
    "memoire_oublier": (["oublie", "efface ma memoire", "efface la memoire", "reinitialise", "supprime mes",
                         "efface tout", "supprime tout", "efface ce que tu sais"], 2.0),
    "aide": (["aide", "help", "que sais-tu faire", "tu sais faire", "tu peux faire", "sais-tu faire", "que sais tu faire", "que peux-tu faire", "que peux tu faire",
              "tes capacites", "fonctionnalites", "comment t'utiliser", "exemples"], 2.0),
    "salutation": (["bonjour", "salut", "bonsoir", "hello", "coucou", "merci", "hey", "bonne journee"], 1.0),
}

STRATEGY_WORDS = {
    "astar": ["a*", "a etoile", "astar", "a star", "a-star"], "bfs": ["bfs", "largeur", "breadth"],
    "ucs": ["ucs", "cout uniforme", "dijkstra", "uniform"], "greedy": ["greedy", "glouton", "gloutonne", "vorace"],
    "dfs": ["dfs", "profondeur d'abord", "en profondeur", "depth"], "wastar": ["a* pondere", "weighted", "wa*", "pondere"],
}
AGENT_WORDS = {"minimax": ["minimax", "alpha-beta", "alpha beta", "alphabeta"], "mcts": ["mcts", "monte carlo", "monte-carlo", "uct"],
               "qlearning": ["q-learning", "qlearning", "q learning", "renforcement", "agent appris"],
               "aleatoire": ["aleatoire", "hasard", "random"]}
DIFFICULTY = {"facile": ["facile", "debutant", "simple", "doucement"], "moyen": ["moyen", "normal", "intermediaire"],
              "difficile": ["difficile", "dur", "expert", "fort", "impossible a battre", "sans pitie"]}


@dataclass
class Reading:
    intents: dict[str, float]
    domain: str | None
    evidence: dict[str, list[str]] = field(default_factory=dict)
    followup: str | None = None          # intention héritée du contexte
    followup_args: dict | None = None


# ---------------------------------------------------------------------- #
# Détection
# ---------------------------------------------------------------------- #
def detect_domain(t: str) -> tuple[str | None, list[str]]:
    best, best_hits = None, []
    for dom, words in DOMAIN_WORDS.items():
        hits = [w for w in words if has_any(t, [w])]
        if dom == "navigation":
            cities = find_cities(t)
            if len(cities) >= 2:
                hits += [c for c in cities]
            elif cities and has_any(t, ["aller", "route", "itineraire", "trajet", "chemin", "de", "vers"]):
                hits += cities
        if dom == "equation" and re.search(r"\d*\s*x\s*[-+*/=]|=\s*-?\d*\s*x", t):
            hits.append("<expression en x>")
        if dom == "arithmetique" and re.search(r"(fais|faire|obtenir|atteindre|cible)\s+\d+", t) and len(numbers_in(t)) >= 3:
            hits.append("<nombres + cible>")
        if dom == "excel" and re.search(r"\w+\.xlsx?", t):
            hits.append("<fichier .xlsx>")
        weight = len(hits) + (0.5 if dom != "excel" else 0)
        if hits and (best is None or weight > len(best_hits) + (0.5 if best != "excel" else 0)):
            best, best_hits = dom, hits
    return best, best_hits


def read(message: str, ctx=None) -> Reading:
    t = norm(message)
    domain, dom_hits = detect_domain(t)
    scores, evidence = {}, {}
    for intent, (words, w) in INTENT_WORDS.items():
        hits = [x for x in words if has_any(t, [x])]
        if hits:
            scores[intent] = min(1.0, w * (0.45 + 0.2 * (len(hits) - 1)))
            evidence[intent] = hits
    # indices structurels
    if domain in PROBLEM_DOMAINS and not scores.get("comparer") and not scores.get("verifier_heuristique"):
        if not scores.get("connaissances") or domain in ("equation", "arithmetique") and _has_payload(t, domain):
            scores["resoudre"] = max(scores.get("resoudre", 0), 0.55 if _has_payload(t, domain) else 0.4)
            evidence.setdefault("resoudre", []).append(f"<domaine {domain}>")
    if domain in GAME_DOMAINS and not any(scores.get(i) for i in ("jeu_conseil", "jeu_match", "jeu_tournoi", "rl_entrainer", "connaissances")):
        if has_any(t, ["joue", "jouer", "jouons", "partie", "affronter", "affronte", "t'affronter", "se fait un", "fait un"]):
            scores["partie_demarrer"] = max(scores.get("partie_demarrer", 0), 0.6)
    if domain in GAME_DOMAINS and re.search(r"apres\s+(?:les coups\s+)?[a-h]?\d", t):
        scores["jeu_conseil"] = max(scores.get("jeu_conseil", 0), 0.75)
        evidence.setdefault("jeu_conseil", []).append("<séquence de coups>")
    if sum(1 for a in AGENT_WORDS.values() if has_any(t, a)) >= 2 and has_any(t, ["contre", "vs", "versus", "face"]):
        scores["jeu_match"] = max(scores.get("jeu_match", 0), 0.7)
        evidence.setdefault("jeu_match", []).append("<deux agents>")
    if scores.get("jeu_tournoi"):
        scores["jeu_match"] = min(scores.get("jeu_match", 0), 0.3)
    if domain != "excel" and "excel_calculer" in scores and not re.search(r"\.xlsx|fichier|colonne|classeur", t):
        scores["excel_calculer"] *= 0.3
    if scores.get("excel_colonne"):
        scores["excel_calculer"] = min(scores.get("excel_calculer", 0), 0.3)
    if domain == "excel" and scores.get("excel_itineraires"):
        scores["resoudre"] = min(scores.get("resoudre", 0), 0.2)
    if not scores.get("connaissances") and re.match(r"(comment|pourquoi|qu'est|qu est|quelle difference|est-ce que|a quoi)", t) \
            and not domain and not any(v >= 0.6 for v in scores.values()):
        scores["connaissances"] = 0.45
        evidence.setdefault("connaissances", []).append("<question ouverte>")
    if scores.get("connaissances") and (domain is None or not _has_payload(t, domain)):
        for k in ("resoudre", "partie_demarrer"):
            if k in scores:
                scores[k] *= 0.5
    if scores.get("aide") and domain and _has_payload(t, domain) and domain != "excel":
        scores["aide"] *= 0.3                   # « aide-moi à isoler x dans ... » : une demande d'action
    if scores.get("aide") and scores.get("connaissances"):
        scores["connaissances"] *= 0.4          # « que sais-tu faire ? » est une demande d'aide
    if scores.get("salutation") and len(t.split()) > 4:
        scores["salutation"] *= 0.3
    if dom_hits:
        evidence["domaine"] = dom_hits
    reading = Reading(scores, domain, evidence)
    if ctx is not None:
        _context(reading, t, ctx)
    return reading


def _has_payload(t: str, domain: str) -> bool:
    if domain == "navigation":
        return len(find_cities(t)) >= 1
    if domain == "equation":
        return "=" in t
    if domain == "arithmetique":
        return len(numbers_in(t)) >= 2
    return True


def _context(r: Reading, t: str, ctx):
    """Interprétation dépendant du contexte de la conversation (mémoire de travail)."""
    # 1. coup pendant une partie
    if any(r.intents.get(i, 0) >= 0.6 for i in ("memoire_retenir", "memoire_consulter", "memoire_oublier", "aide")):
        return
    if ctx.game and not r.domain and not any(r.intents.get(i, 0) >= 0.6 for i in ("jeu_conseil", "connaissances", "aide", "memoire_retenir")):
        mv = extract_move(t, ctx.game["game"])
        if mv:
            r.followup, r.followup_args = "partie_jouer", {"coup": mv}
            r.evidence["contexte"] = [f"partie de {ctx.game['game']} en cours", f"coup « {mv} »"]
            return
    if ctx.game and r.intents.get("jeu_conseil") and not r.domain:
        g = ctx.game
        r.followup, r.followup_args = "jeu_conseil", {"game": g["game"], "params": g["params"], "moves": list(g["moves"]),
                                                      "agent": "minimax:temps=1"}
        r.evidence["contexte"] = ["conseil sur la partie en cours"]
        return
    # 2. suivi d'une résolution : « et avec BFS ? », « en tree search », « avec manhattan »
    last = ctx.last_call
    if last and last[0] in ("resoudre", "comparer", "verifier_heuristique") and r.domain in (None, last[1].get("problem")) \
            and not (r.domain == "navigation" and len(find_cities(t)) >= 1):
        tool, args = last
        changes = {}
        s = extract_strategy(t)
        if s:
            changes["strategy"] = s
        m = extract_mode(t)
        if m:
            changes["mode"] = m
        h = extract_heuristic(t, args["problem"])
        if h:
            changes["heuristic"] = h
        p = extract_preset(t, args["problem"])
        if p:
            changes["params"] = {**args.get("params", {}), "preset": p}
        short = len(t.split()) <= 9
        if changes and short and not any(r.intents.get(i, 0) >= 0.7 for i in ("connaissances", "memoire_retenir")):
            new_tool = tool
            if r.intents.get("comparer"):
                new_tool = "comparer"
            elif "strategy" in changes or "mode" in changes:
                new_tool = "resoudre"
            elif r.intents.get("verifier_heuristique"):
                new_tool = "verifier_heuristique"
            new = {**args, **changes}
            if "strategy" in changes:
                new["_explicit_strategy"] = True
            r.followup, r.followup_args = new_tool, new
            r.evidence["contexte"] = [f"suivi de {tool}"] + [f"{k} → {v}" for k, v in changes.items() if k != "params"]
            return
        if r.intents.get("comparer") and short:
            r.followup, r.followup_args = "comparer", {k: v for k, v in args.items() if k in ("problem", "params", "heuristic")}
            r.evidence["contexte"] = [f"comparaison du dernier problème ({args['problem']})"]
            return
        if r.intents.get("verifier_heuristique") and short:
            r.followup, r.followup_args = "verifier_heuristique", {k: v for k, v in args.items() if k in ("problem", "params", "heuristic")}
            r.evidence["contexte"] = [f"heuristique du dernier problème ({args['problem']})"]
            return
    if last and last[0] == "resoudre" and last[1].get("problem") == "navigation" and r.domain in (None, "navigation") \
            and not any(r.intents.get(i, 0) >= 0.6 for i in ("comparer", "verifier_heuristique")):
        cities = find_cities(t)
        if cities and len(t.split()) <= 8:
            new = dict(last[1])
            params = dict(new["params"])
            if len(cities) >= 2:
                params["start"], params["goal"] = cities[0], cities[1]
            else:
                params["goal"] = cities[0]
            new["params"] = params
            r.followup, r.followup_args = "resoudre", new
            r.evidence["contexte"] = ["suivi d'itinéraire"]
            return
    # 3. « exporte ça » : se rapporte au dernier résultat
    if r.intents.get("excel_exporter") and ctx.last_result:
        r.evidence.setdefault("contexte", []).append(f"dernier résultat : {ctx.last_result[0]}")


# ---------------------------------------------------------------------- #
# Extraction des paramètres
# ---------------------------------------------------------------------- #
_CITY_TABLE = sorted(((norm(c), c) for c in CITIES), key=lambda x: -len(x[0]))


def find_cities(t: str) -> list[str]:
    """Villes citées, dans l'ordre d'apparition (tolère les fautes de frappe)."""
    return [c for _, c in city_spans(t)]


def city_spans(t: str) -> list[tuple[int, str]]:
    """(position dans le texte, ville canonique), dans l'ordre d'apparition."""
    found, taken = [], []
    for n, c in _CITY_TABLE:
        for m in re.finditer(rf"(?<![a-z]){re.escape(n)}(?![a-z])", t):
            if not any(a <= m.start() < b for a, b in taken):
                found.append((m.start(), c))
                taken.append((m.start(), m.end()))
    # fautes de frappe : mots ou paires de mots proches d'un nom de ville
    words = [(m.start(), m.group()) for m in re.finditer(r"[a-z'\-]{4,}", t)]
    for i, (pos, w) in enumerate(words):
        if any(a <= pos < b for a, b in taken) or w in _STOP_CITY:
            continue
        cands = [w] + ([w + "-" + words[i + 1][1], w + " " + words[i + 1][1]] if i + 1 < len(words) else [])
        for cand in cands:
            hit = fuzzy(cand, CITIES, 0.84)
            if hit and hit not in [c for _, c in found]:
                found.append((pos, hit))
                taken.append((pos, pos + len(cand)))
                break
    return sorted(found)


_STOP_CITY = set("""chemin court plus trouve aller route routes itineraire trajet entre depuis partant
ville villes meilleur strategie quelle comment calcule distance avec rapide vers depart arrivee
moins donne veux""".split())


_SRC = re.compile(r"(?:depuis|partant de|partir de|en partant d[eu]?|au depart d[eu]?|je pars d[eu]?|je quitte|provenance d[eu]?)"
                  r"\s+(?:la |le |l')?$")


def extract_route(t: str, ctx=None) -> dict:
    spans = city_spans(t)
    cities = [c for _, c in spans]
    out = {}
    if len(cities) >= 2:
        (pa, a), (pb, b) = spans[0], spans[1]
        # « pour aller à B depuis A » / « vers B en partant de A » : le marqueur de départ précède la 2e ville
        if _SRC.search(t[:pb].rstrip() + " ") or _SRC.search(t[:pb]):
            if not (_SRC.search(t[:pa]) or _SRC.search(t[:pa].rstrip() + " ")):
                a, b = b, a
        out = {"start": a, "goal": b}
    elif len(cities) == 1:
        c = cities[0]
        if re.search(rf"(depuis|de|du|partant de|entre)\s+{re.escape(norm(c))}", t) and not re.search(rf"(a|vers|jusqu'a|pour)\s+{re.escape(norm(c))}", t):
            out = {"start": c}
        else:
            out = {"goal": c}
    if has_any(t, ["chez moi", "ma ville", "de la maison"]) and ctx and ctx.memory.pref("ville"):
        out.setdefault("start", ctx.memory.pref("ville"))
    return out


def extract_strategy(t: str) -> str | None:
    for s in ("wastar", "astar", "bfs", "ucs", "greedy", "dfs"):
        if has_any(t, STRATEGY_WORDS[s]):
            return s
    return None


def extract_mode(t: str) -> str | None:
    if has_any(t, ["tree", "tree-search", "tree search", "arbre", "sans memoire"]):
        return "tree"
    if has_any(t, ["graph", "graph-search", "graph search", "graphe", "avec memoire"]):
        return "graph"
    return None


def extract_heuristic(t: str, problem: str) -> str | None:
    if problem not in api.PROBLEMS:
        return None
    heur = list(api.PROBLEMS[problem]["cls"].heuristics)
    for h in sorted(heur, key=len, reverse=True):
        variants = {h, h.replace("_", " "), h.replace("_", "-")}
        if h == "vol_oiseau":
            variants |= {"vol d'oiseau", "vol d oiseau"}
        if h == "vol_oiseau_x2":
            variants |= {"vol d'oiseau x2", "vol d'oiseau double", "double du vol d'oiseau", "vol d'oiseau fois 2"}
        if h == "zero":
            variants = {"zero", "heuristique nulle", "h = 0", "h=0"}
        if any(has_any(t, [v]) for v in variants):
            return h
    for w in re.findall(r"[a-z_]{5,}", t):
        hit = fuzzy(w, heur, 0.85)
        if hit:
            return hit
    return None


def extract_preset(t: str, problem: str) -> str | None:
    mod = api.PROBLEMS.get(problem, {}).get("module")
    presets = list(getattr(mod, "PRESETS", {}))
    if not presets:
        return None
    if problem == "npuzzle":
        big = has_any(t, ["15", "4x4", "4 x 4", "15-puzzle", "15 puzzle"])
        if has_any(t, ["insoluble", "impossible", "sans solution"]):
            return "insoluble"
        if has_any(t, ["difficile", "dur", "complique"]):
            return "15_difficile" if big else "difficile"
        if has_any(t, ["moyen"]):
            return "moyen"
        if has_any(t, ["facile", "simple"]):
            return "15_facile" if big else "facile"
        return "15_facile" if big else None
    if problem == "labyrinthe":
        for p, words in {"sans_solution": ["sans solution", "sans issue", "impossible", "ferme"],
                         "complexe": ["complexe", "grand", "difficile", "gros"], "pondere": ["pondere", "terrains", "couts"],
                         "portails": ["portail", "portails", "teleport"], "diagonal": ["diagonal", "diagonale", "8 directions"],
                         "moyen": ["moyen"], "simple": ["simple", "facile", "petit"]}.items():
            if has_any(t, words):
                return p
        return None
    if problem == "hanoi":
        return None
    if problem == "arithmetique":
        if has_any(t, ["compte est bon"]) and len(numbers_in(t)) < 3:
            return "compte_est_bon"
        return None
    if problem == "equation":
        for p, words in {"sans_solution": ["sans solution"], "infinie": ["infinite", "infinie"],
                         "fractions": ["fraction", "fractions"]}.items():
            if has_any(t, words) and "=" not in t:
                return p
        return None
    for p in presets:
        if has_any(t, [p, p.replace("_", " ")]):
            return p
    return None


def extract_equation(raw: str) -> str | None:
    s = raw.replace("−", "-").replace("×", "*").replace("X", "x")
    m = re.search(r"[0-9x(][0-9x+\-*/.,()\s]*=[\s0-9x+\-*/.,()]*[0-9x)]", s)
    if m and "x" in m.group():
        eq = re.sub(r"\s+", " ", m.group()).strip()
        return eq.replace(",", ".")
    return None


def extract_arith(t: str) -> dict:
    nums = [clean_num(x) for x in numbers_in(t)]
    target = None
    m = re.search(r"(?:fais|faire|obtenir|atteindre|cible|donne|egal(?:e)? a|pour avoir|arriver a|trouver)\s*:?\s*(-?\d+(?:[.,]\d+)?)", t)
    if m:
        target = clean_num(float(m.group(1).replace(",", ".")))
        idx = len(re.findall(r"(?<![a-z])-?\d+(?:[.,]\d+)?", t[:m.start(1)]))
        nums = nums[:idx] + nums[idx + 1:]
    elif has_any(t, ["jeu du 24", "24 avec"]):
        target = 24
        if 24 in nums and nums.count(24) == 1 and len(nums) > 4:
            nums.remove(24)
        elif nums and nums[0] == 24:
            nums = nums[1:]
    out = {}
    if nums:
        out["numbers"] = " ".join(str(n) for n in nums)
    if target is not None:
        out["target"] = target
    if has_any(t, ["pas obligé", "pas besoin de tous", "pas tous", "sans tous"]):
        out["use_all"] = False
    return out


def extract_problem_args(problem: str, raw: str, t: str, ctx=None) -> dict:
    args: dict = {"problem": problem}
    params: dict = {}
    if problem == "navigation":
        params.update(extract_route(t, ctx))
    elif problem == "equation":
        eq = extract_equation(raw)
        if eq:
            params["equation"] = eq
    elif problem == "arithmetique":
        params.update(extract_arith(t))
    elif problem == "npuzzle":
        nums = [int(x) for x in re.findall(r"\b\d{1,2}\b", t)]
        if len(nums) in (9, 16):          # validité vérifiée par la couche de validation
            params["tiles"] = " ".join(map(str, nums))
    elif problem == "hanoi":
        m = re.search(r"(\d+|[a-z]+)\s+disques?", t)
        if m and word_number(m.group(1)):
            params["disks"] = word_number(m.group(1))
        m = re.search(r"(\d+|[a-z]+)\s+(tiges|piquets|poteaux)", t)
        if m and word_number(m.group(1)):
            params["pegs"] = word_number(m.group(1))
    elif problem == "labyrinthe":
        if has_any(t, ["diagonale", "diagonales", "8 directions"]):
            params["diagonal"] = True
    p = extract_preset(t, problem)
    if p and not (problem == "npuzzle" and "tiles" in params):
        params["preset"] = p
    args["params"] = params
    s = extract_strategy(t)
    if s:
        args["strategy"] = s
        args["_explicit_strategy"] = True
    m = extract_mode(t)
    if m:
        args["mode"] = m
    h = extract_heuristic(t, problem)
    if h:
        args["heuristic"] = h
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:s|sec|secondes?)\b", t)
    if m:
        args["temps"] = float(m.group(1).replace(",", "."))
    return args


def extract_agents(t: str) -> list[str]:
    found = []
    for kind, words in AGENT_WORDS.items():
        for w in words:
            for m in re.finditer(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t):
                found.append((m.start(), kind))
    found.sort()
    out, last = [], -100
    for pos, k in found:
        if out and out[-1] == k and pos - last < 15:      # « q-learning (renforcement) » = un seul agent
            continue
        out.append(k)
        last = pos
    temps = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:s|sec|secondes?)\b", t)
    if temps:
        out = [f"{a}:temps={temps.group(1).replace(',', '.')}" if a in ("minimax", "mcts") else a for a in out]
    return out


def extract_difficulty(t: str) -> str | None:
    for level, words in DIFFICULTY.items():
        if has_any(t, words):
            return level
    return None


def extract_game_params(game: str, t: str) -> dict:
    params = {}
    m = re.search(r"(\d+)\s*[x×*]\s*(\d+)", t)
    if game == "tictactoe" and m:
        params["rows"], params["cols"] = int(m.group(1)), int(m.group(2))
        params["k"] = 3 if params["rows"] <= 4 else 4
    if game == "puissance4" and m:
        params["rows"], params["cols"] = int(m.group(1)), int(m.group(2))
    if game == "othello" and m:
        params["size"] = int(m.group(1))
    if game == "nim":
        m2 = re.search(r"(?:tas|piles?)\s*(?:de|:)?\s*((?:\d+[\s,et]*)+)", t)
        if m2:
            params["piles"] = " ".join(re.findall(r"\d+", m2.group(1)))
    return params


def extract_moves(t: str, game: str) -> list[str] | None:
    m = re.search(r"(?:apres|coups?|sequence|historique)\s*:?\s*((?:[a-h]?\d+(?::\d+)?[\s,]+)*[a-h]?\d+(?::\d+)?)", t)
    if not m:
        return None
    toks = re.findall(r"[a-h]?\d+(?::\d+)?", m.group(1))
    return toks or None


def extract_move(t: str, game: str) -> str | None:
    t = t.strip(" .!?")
    if game == "othello":
        if has_any(t, ["passe", "je passe"]):
            return "passe"
        m = re.search(r"\b([a-h])\s*([1-8])\b", t)
        return f"{m.group(1)}{m.group(2)}" if m else None
    if game == "nim":
        m = re.search(r"(\d+)\s*:\s*(\d+)", t) or re.search(r"tas\s*(\d+).*?(\d+)", t)
        if m:
            return f"{m.group(1)}:{m.group(2)}"
        m = re.search(r"(?:prends?|retire|enleve)\s*(\d+).*?tas\s*(\d+)", t)
        return f"{m.group(2)}:{m.group(1)}" if m else None
    m = re.fullmatch(r"(?:je joue |joue |colonne |case |en |la |le |je mets? (?:en |dans )?(?:la )?(?:colonne |case )?)*(\d{1,2})", t)
    if m:
        return m.group(1)
    m = re.search(r"(?:colonne|case|je joue(?: en| dans| la)?|je mets(?: en| dans)?)\s*(\d{1,2})\b", t)
    return m.group(1) if m else None


def extract_game_args(intent: str, game: str | None, raw: str, t: str, ctx=None) -> dict:
    args: dict = {}
    if game:
        args["game"] = game
        params = extract_game_params(game, t)
        if params:
            args["params"] = params
    agents = extract_agents(t)
    level = extract_difficulty(t)
    if intent == "partie_demarrer":
        if agents:
            args["agent"] = agents[0] if ":" in agents[0] or agents[0] in ("aleatoire", "qlearning") else f"{agents[0]}:temps=1"
        elif level:
            args["agent"] = level
        if has_any(t, ["tu commences", "commence toi", "a toi de commencer", "commence en premier", "joue en premier"]):
            args["humain_commence"] = False
    elif intent == "jeu_conseil":
        moves = extract_moves(t, game or "")
        args["moves"] = moves or []
        if agents:
            args["agent"] = agents[0] if ":" in agents[0] else agents[0] + ":temps=1"
    elif intent == "jeu_match":
        if len(agents) >= 1:
            args["first"] = agents[0] if ":" in agents[0] or agents[0] in ("aleatoire", "qlearning") else agents[0] + ":temps=0.3"
        if len(agents) >= 2:
            args["second"] = agents[1] if ":" in agents[1] or agents[1] in ("aleatoire", "qlearning") else agents[1] + ":temps=0.3"
    elif intent == "jeu_tournoi":
        m = re.search(r"(\d+)\s*parties", t)
        if m:
            args["n"] = int(m.group(1))
        if len(agents) >= 1:
            args["a"] = agents[0] if ":" in agents[0] or agents[0] in ("aleatoire", "qlearning") else agents[0] + ":temps=0.1"
        if len(agents) >= 2:
            args["b"] = agents[1] if ":" in agents[1] or agents[1] in ("aleatoire", "qlearning") else agents[1] + ":temps=0.1"
    elif intent == "rl_entrainer":
        m = re.search(r"(\d[\d\s]*)\s*(?:parties|episodes|epis)", t)
        if m:
            args["episodes"] = int(m.group(1).replace(" ", ""))
    return args


def extract_excel_args(intent: str, raw: str, t: str) -> dict:
    from . import excel_tools
    args: dict = {}
    m = re.search(r"([\w\-]+)\.xlsx?", t)
    if m:
        args["fichier"] = m.group(1) + ".xlsx"
    else:
        for f in excel_tools.list_files() if excel_tools.available() else []:
            stem = norm(f.rsplit(".", 1)[0])
            if "_aussi" not in stem and (has_any(t, [stem]) or has_any(t, [stem.rstrip("s")])):
                args["fichier"] = f
                break
    if intent == "excel_calculer":
        for op, words in {"somme": ["somme", "total", "additionne"], "moyenne": ["moyenne", "en moyenne"],
                          "max": ["max", "maximum", "plus grand", "plus grande"], "min": ["min", "minimum", "plus petit", "plus petite"],
                          "mediane": ["mediane"], "ecart_type": ["ecart type", "ecart-type"], "nombre": ["combien", "nombre"]}.items():
            if has_any(t, words):
                args["operation"] = op
                break
        if args.get("fichier") and excel_tools.available():
            try:
                headers = excel_tools.read({"fichier": args["fichier"]})["colonnes"]
            except Exception:  # noqa: BLE001 — fichier introuvable : la validation le signalera
                headers = []
            by = re.search(r"\bpar\s+([a-z\-']+)", t)
            if by:
                hit = fuzzy(by.group(1), headers, 0.7) or fuzzy(by.group(1).rstrip("s"), headers, 0.7)
                if hit:
                    args["par"] = hit
            for w in re.findall(r"[a-z\-']{3,}", t):
                for cand in (w, w.rstrip("s"), w.rstrip("x")):
                    hit = fuzzy(cand, headers, 0.8)
                    if hit and hit != args.get("par"):
                        args["colonne"] = hit
                        break
                if "colonne" in args:
                    break
    elif intent == "excel_colonne":
        m = re.search(r"colonne\s+([\w\-éèàç' ]+?)\s*(?:=|qui vaut|egale a|egal a|:)\s*(.+?)(?:\s+(?:dans|du|de|au|sur)\s+(?:le\s+)?(?:fichier\s+)?[\w\-]+\.xlsx?|$)", raw, re.I)
        if m:
            args["nom"] = m.group(1).strip()
            args["expression"] = m.group(2).strip().rstrip(".")
    return args


def extract_memory_args(raw: str, t: str) -> dict:
    args: dict = {}
    for pat in (r"moi,?\s+c'?\s?est\s+([a-zà-ÿ\-]+)", r"(?:je m'appelle|je m appelle|mon nom est|mon prenom est)\s+([a-zà-ÿ\-]+)",
                r"appelle[- ]moi\s+([a-zà-ÿ\-]+)"):
        m = re.search(pat, raw, re.I)
        if m and norm(m.group(1)) not in ("comme", "ca", "ainsi", "plutot", "donc"):
            args["nom"] = m.group(1)
            break
    m = re.search(r"(?:j'habite|j habite|je vis|je reside|je suis base)\s+(?:a|à|au|en)\s+(.+?)(?:[.,!]|$)", raw, re.I)
    if m:
        args["ville"] = fuzzy(m.group(1).strip(), CITIES, 0.7) or m.group(1).strip()
    if has_any(t, ["je prefere", "par defaut", "j'aime", "utilise toujours", "toujours utiliser"]):
        s = extract_strategy(t)
        if s:
            args["strategie"] = s
        md = extract_mode(t)
        if md:
            args["mode"] = md
        ag = extract_agents(t)
        if ag:
            args["agent"] = ag[0]
        dom, _ = detect_domain(t)
        if dom in GAME_DOMAINS and not ag:
            args["jeu"] = dom
        lv = extract_difficulty(t)
        if lv and not s:
            args["niveau"] = lv
    m = re.search(r"(?:retiens|souviens[- ]toi|memorise|n'oublie pas)\s+(?:que|qu'|bien que)?\s*(.+)", raw, re.I)
    if m and not args:
        args["fait"] = m.group(1).strip()
    return args


def extract_forget(t: str) -> dict:
    if has_any(t, ["preference", "preferences"]):
        for k in ("strategie", "mode", "agent", "ville", "jeu", "niveau"):
            if has_any(t, [k]):
                return {"quoi": k}
    if has_any(t, ["faits", "ce que je t'ai dit"]):
        return {"quoi": "faits"}
    return {"quoi": "tout"}


def extract(intent: str, domain: str | None, raw: str, ctx=None) -> dict:
    """Arguments de l'outil `intent` extraits symboliquement du message."""
    t = norm(raw)
    if intent in ("resoudre", "comparer", "verifier_heuristique"):
        if domain not in PROBLEM_DOMAINS:
            return {}
        args = extract_problem_args(domain, raw, t, ctx)
        if intent != "resoudre":
            args = {k: v for k, v in args.items() if k in ("problem", "params", "heuristic")}
        return args
    if intent in ("partie_demarrer", "jeu_conseil", "jeu_match", "jeu_tournoi", "rl_entrainer"):
        return extract_game_args(intent, domain if domain in GAME_DOMAINS else None, raw, t, ctx)
    if intent == "partie_jouer":
        mv = extract_move(t, ctx.game["game"]) if ctx and ctx.game else None
        return {"coup": mv} if mv else {}
    if intent.startswith("excel_"):
        return extract_excel_args(intent, raw, t)
    if intent == "connaissances":
        return {"question": raw.strip()}
    if intent == "memoire_retenir":
        return extract_memory_args(raw, t)
    if intent == "memoire_oublier":
        return extract_forget(t)
    return {}
