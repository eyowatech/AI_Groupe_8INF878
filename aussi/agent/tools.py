"""Registre d'outils de l'orchestrateur + validation symbolique.

Chaque capacité d'AUSSI est exposée comme un OUTIL : nom, module, description,
schéma d'arguments (JSON Schema, réutilisable tel quel par un LLM), niveau
d'effet de bord et fonction d'exécution. L'orchestrateur ne peut appeler QUE
ces outils (liste blanche).

Validation symbolique (le « garde-fou » de l'architecture neurosymbolique) :
avant toute exécution, `validate()` vérifie et répare les arguments à l'aide
des connaissances du domaine (villes existantes, préréglages, heuristiques du
problème, coups légaux, fichiers du bac à sable...). Elle lève :
  * NeedInfo : une information obligatoire manque -> question à l'utilisateur ;
  * Invalid  : valeur impossible -> explication + propositions.
Une proposition (règles, réseau de neurones ou LLM) qui ne passe pas la
validation n'est jamais exécutée.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import api, game_api
from ..core import STRATEGIES, make_agent
from ..core.agents import parse_spec
from ..problems.navigation import CITIES
from . import excel_tools, rag
from .memory import PREFERENCES
from .text import close_matches, fuzzy, norm


class NeedInfo(Exception):
    def __init__(self, slot: str, question: str, options: list[str] | None = None):
        super().__init__(question)
        self.slot, self.question, self.options = slot, question, options or []


class Invalid(Exception):
    def __init__(self, message: str, options: list[str] | None = None, slot: str | None = None):
        super().__init__(message)
        self.options, self.slot = options or [], slot


@dataclass
class Tool:
    name: str
    module: str
    label: str
    description: str
    properties: dict
    required: list[str]
    run: Callable[[dict, Any], dict]
    validate: Callable[[dict, Any], dict] | None = None
    effect: str = "lecture"          # lecture | ecriture | destructif
    examples: list[str] = field(default_factory=list)

    def schema(self) -> dict:
        return {"name": self.name, "description": f"[{self.module}] {self.description}",
                "input_schema": {"type": "object", "required": self.required, "properties": self.properties}}


GAME_ALIASES = {"tictactoe": "Tic-Tac-Toe", "puissance4": "Puissance 4", "nim": "Nim", "othello": "Othello"}
DIFFICULTY_AGENTS = {"facile": "minimax:profondeur=1", "moyen": "mcts:temps=0.5", "difficile": "minimax:temps=1.5"}


# ---------------------------------------------------------------------- #
# Validateurs (couche symbolique)
# ---------------------------------------------------------------------- #
def _check_problem_defaults(args, ctx):
    """Comparer / vérifier : les paramètres manquants prennent les valeurs par défaut du catalogue."""
    prob = args.get("problem")
    if prob in api.PROBLEMS:
        params = dict(args.get("params") or {})
        for k, spec in api.PROBLEMS[prob]["params"].items():
            if "default" in spec and k not in params and not params.get("preset"):
                params[k] = spec["default"]
        args["params"] = params
    return _check_problem(args, ctx)


def _check_problem(args, ctx):
    prob = args.get("problem")
    if not prob:
        raise NeedInfo("problem", "Quel problème veux-tu que je résolve ?",
                       [api.PROBLEMS[p]["label"] for p in api.PROBLEMS])
    if prob not in api.PROBLEMS:
        hit = fuzzy(prob, api.PROBLEMS, 0.6) or next((k for k, v in api.PROBLEMS.items()
                                                       if norm(v["label"]) == norm(prob)), None)
        if not hit:
            raise Invalid(f"Je ne connais pas le problème « {prob} ».", [v["label"] for v in api.PROBLEMS.values()], "problem")
        args["problem"] = prob = hit
    params = dict(args.get("params") or {})
    mod = api.PROBLEMS[prob]["module"]
    presets = list(getattr(mod, "PRESETS", {}))
    if params.get("preset") and params["preset"] not in presets:
        hit = fuzzy(params["preset"], presets, 0.6)
        if not hit:
            raise Invalid(f"Pas d'instance « {params['preset']} » pour ce problème.", presets, "preset")
        params["preset"] = hit
    if prob == "navigation":
        for slot, q in (("start", "D'où pars-tu ?"), ("goal", "Où veux-tu aller ?")):
            v = params.get(slot)
            if not v:
                pref = ctx.memory.pref("ville") if slot == "start" and ctx else None
                if pref:
                    params[slot] = pref
                    ctx.notes.append(f"départ par défaut : {pref} (ta ville mémorisée)")
                    continue
                raise NeedInfo(f"params.{slot}", q, _city_options(params))
            hit = fuzzy(v, CITIES, 0.75)
            if not hit:
                raise Invalid(f"« {v} » n'est pas dans mon réseau routier.",
                              close_matches(v, CITIES) or sorted(CITIES)[:6], f"params.{slot}")
            params[slot] = hit
        if params["start"] == params["goal"]:
            raise Invalid("Le départ et l'arrivée sont identiques.", [], "params.goal")
    elif prob == "arithmetique" and not params.get("preset"):
        if not params.get("numbers"):
            raise NeedInfo("params.numbers", "Avec quels nombres ? (ex. « 3 3 8 8 »)",
                           ["3 3 8 8 → 24", "2 3 5 7 → 24", "1 5 5 5 → 24"])
        if params.get("target") is None:
            raise NeedInfo("params.target", "Quelle cible faut-il atteindre ?", ["24", "100"])
    elif prob == "equation" and not params.get("preset"):
        if not params.get("equation"):
            raise NeedInfo("params.equation", "Quelle équation ? (ex. « 5x - 7 = 2x + 8 »)",
                           ["5x - 7 = 2x + 8", "3(x+2) = 2x - 1"])
    elif prob == "npuzzle" and params.get("tiles"):
        tiles = [int(t) for t in str(params["tiles"]).replace(",", " ").split()]
        n = int(len(tiles) ** 0.5)
        if n * n != len(tiles) or sorted(tiles) != list(range(n * n)):
            raise Invalid("Les tuiles doivent être une permutation de 0..n²−1 (0 = case vide).", ["facile", "difficile"], "preset")
    # construire le problème : toute erreur de paramètre est attrapée ICI, pas pendant l'exécution
    try:
        api.build_problem(prob, params, args.get("heuristic"))
    except ValueError as e:
        heur = list(api.PROBLEMS[prob]["cls"].heuristics)
        if args.get("heuristic") and args["heuristic"] not in heur:
            hit = fuzzy(args["heuristic"], heur, 0.6)
            if hit:
                args["heuristic"] = hit
                return _check_problem(args | {"params": params}, ctx)
            raise Invalid(f"L'heuristique « {args['heuristic']} » n'existe pas pour ce problème.", heur, "heuristic")
        raise Invalid(str(e), presets, "params")
    args["params"] = params
    if args.get("strategy"):
        s = args["strategy"]
        if s not in STRATEGIES:
            hit = fuzzy(s, STRATEGIES, 0.5)
            if not hit:
                raise Invalid(f"Stratégie inconnue « {s} ».", list(STRATEGIES), "strategy")
            args["strategy"] = hit
    return args


def _city_options(params):
    hub = ["Montréal", "Québec", "Chicoutimi", "Sherbrooke", "Gaspé", "Trois-Rivières"]
    return [c for c in hub if c not in params.values()][:5]


def _check_solve(args, ctx):
    args = _check_problem(args, ctx)
    if ctx:
        args.setdefault("strategy", ctx.memory.pref("strategie") or "astar")
        args.setdefault("mode", ctx.memory.pref("mode") or "graph")
    if args.get("mode") not in (None, "graph", "tree"):
        args["mode"] = "tree" if "tree" in norm(args["mode"]) or "arbre" in norm(args["mode"]) else "graph"
    return args


def _check_game(args, ctx, require_moves=False):
    g = args.get("game")
    if not g:
        if ctx and ctx.game:
            args["game"] = ctx.game["game"]
            args.setdefault("params", ctx.game["params"])
            g = args["game"]
        else:
            pref = ctx.memory.pref("jeu") if ctx else None
            if pref:
                args["game"] = g = pref
            else:
                raise NeedInfo("game", "À quel jeu ?", list(GAME_ALIASES.values()))
    if g not in game_api.GAMES:
        hit = fuzzy(g, game_api.GAMES, 0.6) or fuzzy(g, {norm(v): k for k, v in GAME_ALIASES.items()}, 0.6)
        if hit not in game_api.GAMES:
            hit = next((k for k, v in GAME_ALIASES.items() if norm(v) == norm(g)), None)
        if not hit:
            raise Invalid(f"Je ne connais pas le jeu « {g} ».", list(GAME_ALIASES.values()), "game")
        args["game"] = hit
    try:
        game = game_api.build_game(args["game"], args.get("params"))
        game_api.replay(game, args.get("moves"))
    except ValueError as e:
        raise Invalid(str(e), [], "moves") from e
    for key in ("agent", "first", "second", "a", "b"):
        if args.get(key):
            spec = DIFFICULTY_AGENTS.get(args[key], args[key])
            try:
                parse_spec(spec)
            except ValueError as e:
                raise Invalid(str(e), ["minimax", "mcts", "qlearning", "aleatoire"], key) from e
            if spec.startswith("qlearning") and args["game"] not in ("tictactoe", "nim"):
                raise Invalid("Le Q-learning tabulaire n'est disponible qu'au Tic-Tac-Toe 3×3 et au Nim "
                              "(espace d'états trop grand ailleurs).", ["minimax", "mcts"], key)
            args[key] = spec
    return args


def _check_excel(args, ctx, need_column=False):
    if not excel_tools.available():
        raise Invalid("Le module Excel nécessite openpyxl (pip install openpyxl).")
    if not args.get("fichier"):
        files = [f for f in excel_tools.list_files() if "_aussi" not in f]
        if len(files) == 1:
            args["fichier"] = files[0]
        else:
            raise NeedInfo("fichier", "Sur quel fichier Excel ?", files)
    try:
        args["fichier"] = excel_tools.resolve(args["fichier"]).name
    except FileNotFoundError:
        raise Invalid(f"Je ne trouve pas « {args['fichier']} » dans le dossier de fichiers.",
                      excel_tools.list_files(), "fichier") from None
    if need_column and not args.get("colonne"):
        cols = excel_tools.read({"fichier": args["fichier"]})
        nums = [c["colonne"] for c in cols["profil_colonnes"] if c["type"] == "nombre"]
        raise NeedInfo("colonne", "Sur quelle colonne ?", nums)
    return args


# ---------------------------------------------------------------------- #
# Exécution
# ---------------------------------------------------------------------- #
def run_solve(args, ctx):
    req = {k: args.get(k) for k in ("problem", "params", "strategy", "mode", "heuristic")}
    req["limits"] = {"max_time": float(args.get("temps", 10)), "max_memory_nodes": 1_500_000}
    res = api.solve(req)
    # Récupération d'erreur : arrêt de travail en Tree-Search -> on relance en Graph-Search
    if res["status"] == "arret" and req["mode"] == "tree" and ctx:
        ctx.notes.append(f"Tree-Search arrêté ({res['message']}) : relance automatique en Graph-Search.")
        ctx.recovered = True
        res = api.solve(req | {"mode": "graph"})
    if res["status"] == "arret" and req["strategy"] in ("bfs", "ucs", "dfs") and ctx and not args.get("_explicit_strategy"):
        ctx.notes.append(f"{req['strategy'].upper()} a atteint la limite : relance automatique avec A*.")
        ctx.recovered = True
        res = api.solve(req | {"strategy": "astar", "mode": "graph"})
    return res


def run_compare(args, ctx):
    req = {k: args.get(k) for k in ("problem", "params", "heuristic")}
    req["limits"] = {"max_time": 1.5, "max_memory_nodes": 400_000}
    return api.compare(req)


def run_check(args, ctx):
    return api.check({k: args.get(k) for k in ("problem", "params", "heuristic")})


def run_game_start(args, ctx):
    game = game_api.build_game(args["game"], args.get("params"))
    first, second = game.players()
    human_first = args.get("humain_commence", True)
    agent = args.get("agent") or (ctx.memory.pref("agent") if ctx else None) or "minimax:temps=1"
    agent = DIFFICULTY_AGENTS.get(agent, agent)
    ctx.game = {"game": args["game"], "params": args.get("params") or {}, "moves": [],
                "agent": agent, "human": first if human_first else second}
    out = {"message": f"Nouvelle partie de {game.summary()} contre {make_agent(agent).describe()}."}
    if not human_first:
        out["reponse_ia"] = _ai_move(ctx)
    out["position"] = _position(ctx)
    return out


def run_game_move(args, ctx):
    if not ctx.game:
        raise Invalid("Aucune partie en cours.", ["Joue au Puissance 4 contre moi", "Joue au morpion"])
    g = ctx.game
    game = game_api.build_game(g["game"], g["params"])
    state = game_api.replay(game, g["moves"])
    if game.is_terminal(state):
        raise Invalid("La partie est terminée.", ["Nouvelle partie"])
    move = str(args.get("coup", "")).strip()
    try:
        action = game.parse_action(state, move)
    except ValueError:
        legal = [game.action_to_str(a) for a in game.actions(state)]
        raise Invalid(f"Le coup « {move} » est illégal.", legal[:12], "coup") from None
    g["moves"].append(game.action_to_str(action))
    out = {"coup_humain": game.action_to_str(action)}
    state = game.result(state, action)
    if not game.is_terminal(state):
        out["reponse_ia"] = _ai_move(ctx)
    out["position"] = _position(ctx)
    if out["position"]["terminal"]:
        _record_outcome(ctx, game, game_api.replay(game, g["moves"]))
    return out


def _ai_move(ctx):
    g = ctx.game
    res = game_api.decide({"game": g["game"], "params": g["params"], "moves": g["moves"], "agent": g["agent"]})
    g["moves"].append(res["decision"]["action_str"])
    return res["decision"]


def _position(ctx):
    g = ctx.game
    game = game_api.build_game(g["game"], g["params"])
    state = game_api.replay(game, g["moves"])
    pos = game_api.describe_state(game, state)
    pos["cells"] = list(getattr(state, "cells", [])) or None
    pos["piles"] = list(getattr(state, "piles", [])) or None
    pos["game"], pos["moves"] = g["game"], list(g["moves"])
    pos["humain"] = game.player_to_str(g["human"])
    pos["dims"] = {"rows": getattr(game, "rows", getattr(game, "n", None)), "cols": getattr(game, "cols", getattr(game, "n", None))}
    return pos


def _record_outcome(ctx, game, state):
    w = game.winner(state)
    outcome = "nulle" if w is None else ("victoire" if w == ctx.game["human"] else "defaite")
    ctx.memory.record_game(outcome)
    ctx.notes.append({"victoire": "Bravo, tu as gagné !", "defaite": "AUSSI gagne cette partie.",
                      "nulle": "Partie nulle."}[outcome])


def run_decide(args, ctx):
    return game_api.decide({"game": args["game"], "params": args.get("params"), "moves": args.get("moves") or [],
                            "agent": args.get("agent") or "minimax:temps=1"})


def run_match(args, ctx):
    return game_api.play({"game": args["game"], "params": args.get("params"),
                          "first": args.get("first") or "minimax:temps=0.3",
                          "second": args.get("second") or "mcts:temps=0.3"})


def run_tournament(args, ctx):
    n = max(2, min(int(args.get("n") or 6), 20))
    return game_api.tournament({"game": args["game"], "params": args.get("params"),
                                "a": args.get("a") or "minimax:temps=0.1", "b": args.get("b") or "mcts:temps=0.1",
                                "n": n, "openings": 2 if args["game"] != "nim" else 0})


def run_train(args, ctx):
    from ..core.rl import learner_for
    game = game_api.build_game(args["game"], args.get("params"))
    episodes = max(1000, min(int(args.get("episodes") or 50_000), 200_000))
    t0 = time.perf_counter()
    learner, report = learner_for(game, episodes, retrain=True)
    vs_mm = _vs_minimax(game, learner)
    return {"jeu": game.summary(), "episodes": episodes, "temps_s": round(time.perf_counter() - t0, 2),
            "etats": len(learner.q), "courbe": report.curve if report else [], "contre_minimax": vs_mm}


def _vs_minimax(game, learner):
    mm = make_agent("minimax:temps=none" if game.name == "tictactoe" else "minimax:temps=0.5")
    out = []
    for q_first in (True, False):
        s = game.initial_state()
        first = game.players()[0]
        while not game.is_terminal(s):
            mine = (game.to_move(s) == first) == q_first
            s = game.result(s, learner.best_action(game, s) if mine else mm.choose(game, s).action)
        w = game.winner(s)
        me = first if q_first else game.opponent(first)
        out.append("nulle" if w is None else "victoire" if w == me else "defaite")
    return out


def run_knowledge(args, ctx):
    facts = ctx.memory.data["faits"] if ctx else []
    return rag.answer({"question": args.get("question", ""), "faits": facts or None}, llm=ctx.llm if ctx else None)


def run_export(args, ctx):
    rows = args.get("lignes")
    title, chart = args.get("titre"), args.get("graphique")
    if not rows and ctx and ctx.last_result:
        tool, res = ctx.last_result
        if tool == "comparer":
            rows = [{"strategie": r["strategy"], "mode": r["mode"], "statut": r["status"], "cout": r["cost"],
                     "profondeur": r["depth"], "noeuds_developpes": r["expanded"], "noeuds_generes": r["generated"],
                     "memoire_max": r["max_memory_nodes"], "temps_s": round(r["time_s"], 5)} for r in res["rows"]]
            for r in rows:
                r["strategie"] = f"{r['strategie']} ({r['mode']})"
            title, chart = "Comparaison", "noeuds_developpes"
        elif tool == "resoudre":
            rows = [{"etape": s["depth"], "action": s["action"] or "(départ)", "cout_cumule": s["g"]} for s in res["steps"]]
            title, chart = "Solution", "cout_cumule"
        elif tool == "jeu_tournoi":
            rows = res["detail"]
            title = "Tournoi"
        elif tool == "rl_entrainer":
            rows = res["courbe"]
            title, chart = "Apprentissage", "victoires"
        elif tool in ("excel_calculer",) and isinstance(res.get("resultat"), dict):
            rows = [{"groupe": k, res["operation"]: v} for k, v in res["resultat"].items()]
            title, chart = "Calcul", res["operation"]
        elif tool == "jeu_match":
            rows = [{"demi_coup": i + 1, "joueur": d["player"], "agent": d["agent"], "coup": d["action_str"],
                     "temps_s": round(d["time_s"], 3)} for i, d in enumerate(res["decisions"])]
            title = "Partie"
    if not rows:
        raise Invalid("Il n'y a encore rien à exporter : lance d'abord une comparaison, une résolution ou un tournoi.",
                      ["Compare les stratégies sur le taquin moyen"])
    name = args.get("fichier") or f"aussi_{(title or 'export').lower()}_{time.strftime('%H%M%S')}.xlsx"
    return excel_tools.export({"lignes": rows, "fichier": name, "titre": title, "graphique": chart})


def run_remember(args, ctx):
    done = []
    if args.get("nom"):
        ctx.memory.set_name(args["nom"])
        done.append(f"tu t'appelles {ctx.memory.name}")
    for key in PREFERENCES:
        if args.get(key) not in (None, ""):
            ctx.memory.set_pref(key, args[key])
            done.append(f"{key} préférée : {args[key]}")
    if args.get("fait"):
        ctx.memory.remember(args["fait"])
        done.append(f"« {args['fait']} »")
    if not done:
        raise NeedInfo("fait", "Que veux-tu que je retienne ?", ["Je préfère A*", "J'habite à Chicoutimi"])
    return {"retenu": done, "memoire": ctx.memory.snapshot()}


def run_recall(args, ctx):
    return {"memoire": ctx.memory.snapshot(), "outil_favori": ctx.memory.favourite_tool()}


def run_forget(args, ctx):
    what = ctx.memory.forget(args.get("quoi") or "tout")
    return {"oublie": what}


def run_help(args, ctx):
    return {"modules": capabilities()}


# ---------------------------------------------------------------------- #
P = {"type": "string"}
PROBLEM_PROPS = {
    "problem": {"type": "string", "enum": list(api.PROBLEMS)},
    "params": {"type": "object", "description": "paramètres du problème (preset, start, goal, numbers, target, equation, tiles, disks...)"},
    "heuristic": P,
}
GAME_PROPS = {"game": {"type": "string", "enum": list(game_api.GAMES)},
              "params": {"type": "object"}, "moves": {"type": "array", "items": P}}

TOOLS: dict[str, Tool] = {}


def _reg(*tools: Tool):
    for t in tools:
        TOOLS[t.name] = t


_reg(
    Tool("resoudre", "Recherche", "Résoudre un problème",
         "Résout un problème (labyrinthe, navigation, taquin, jeu du 24, équation, Hanoï) avec BFS, UCS, Greedy, A*...",
         {**PROBLEM_PROPS, "strategy": {"type": "string", "enum": list(STRATEGIES)},
          "mode": {"type": "string", "enum": ["graph", "tree"]}, "temps": {"type": "number"}},
         ["problem"], run_solve, _check_solve,
         examples=["Trouve le chemin le plus court de Chicoutimi à Montréal", "Résous le taquin difficile",
                   "Résous 5x - 7 = 2x + 8", "Avec 3 3 8 8 fais 24", "Tours de Hanoï à 6 disques"]),
    Tool("comparer", "Recherche", "Comparer les stratégies",
         "Compare BFS, UCS, Greedy et A* en Tree- et Graph-Search sur le même problème.",
         PROBLEM_PROPS, ["problem"], run_compare, _check_problem_defaults,
         examples=["Compare les stratégies sur le labyrinthe complexe"]),
    Tool("verifier_heuristique", "Recherche", "Vérifier une heuristique",
         "Vérifie empiriquement l'admissibilité et la consistance d'une heuristique.",
         PROBLEM_PROPS, ["problem"], run_check, _check_problem_defaults,
         examples=["Est-ce que vol_oiseau_x2 est admissible ?"]),
    Tool("partie_demarrer", "Jeux", "Démarrer une partie",
         "Commence une partie humain contre AUSSI (Minimax, MCTS, Q-learning).",
         {**GAME_PROPS, "agent": P, "humain_commence": {"type": "boolean"}}, ["game"], run_game_start,
         lambda a, c: _check_game(a, c), examples=["Joue au Puissance 4 contre moi"]),
    Tool("partie_jouer", "Jeux", "Jouer un coup",
         "Joue le coup de l'utilisateur dans la partie en cours ; AUSSI répond.",
         {"coup": P}, ["coup"], run_game_move, None, examples=["Je joue 4"]),
    Tool("jeu_conseil", "Jeux", "Conseiller un coup",
         "AUSSI choisit et explique le meilleur coup dans une position.",
         {**GAME_PROPS, "agent": P}, ["game"], run_decide, lambda a, c: _check_game(a, c),
         examples=["Quel est le meilleur coup au Puissance 4 après 4 4 3 ?"]),
    Tool("jeu_match", "Jeux", "Match IA contre IA",
         "Fait jouer deux agents l'un contre l'autre et commente la partie.",
         {**GAME_PROPS, "first": P, "second": P}, ["game"], run_match, lambda a, c: _check_game(a, c),
         examples=["Fais jouer Minimax contre MCTS à Othello"]),
    Tool("jeu_tournoi", "Jeux", "Tournoi",
         "Série de parties entre deux agents en alternant qui commence.",
         {**GAME_PROPS, "a": P, "b": P, "n": {"type": "integer"}}, ["game"], run_tournament,
         lambda a, c: _check_game(a, c), examples=["Tournoi de 10 parties Minimax contre MCTS au Puissance 4"]),
    Tool("rl_entrainer", "Apprentissage", "Entraîner par renforcement",
         "Entraîne un agent Q-learning par auto-apprentissage (Tic-Tac-Toe, Nim) et trace sa courbe d'apprentissage.",
         {"game": {"type": "string", "enum": ["tictactoe", "nim"]}, "params": {"type": "object"},
          "episodes": {"type": "integer"}}, ["game"], run_train,
         lambda a, c: _check_rl(a, c), effect="ecriture", examples=["Entraîne l'agent Q-learning au morpion"]),
    Tool("excel_lire", "Excel", "Lire un classeur",
         "Ouvre un fichier Excel : feuilles, colonnes, aperçu et statistiques.",
         {"fichier": P, "feuille": P}, ["fichier"], lambda a, c: excel_tools.read(a), lambda a, c: _check_excel(a, c),
         examples=["Que contient ventes.xlsx ?"]),
    Tool("excel_calculer", "Excel", "Calculer sur une colonne",
         "Somme, moyenne, min, max, médiane... d'une colonne, éventuellement par groupe.",
         {"fichier": P, "operation": P, "colonne": P, "par": P, "feuille": P}, ["fichier", "colonne"],
         lambda a, c: excel_tools.compute(a), lambda a, c: _check_excel(a, c, need_column=True),
         examples=["Somme des quantités par région dans ventes.xlsx"]),
    Tool("excel_colonne", "Excel", "Ajouter une colonne calculée",
         "Ajoute une colonne = expression sur les colonnes (écrit un nouveau fichier *_aussi.xlsx).",
         {"fichier": P, "nom": P, "expression": P}, ["fichier", "expression"],
         lambda a, c: excel_tools.add_column(a), lambda a, c: _check_expr(a, c), effect="ecriture",
         examples=["Ajoute une colonne Total = Prix * Quantité dans ventes.xlsx"]),
    Tool("excel_itineraires", "Excel", "Itinéraires d'un classeur",
         "Pour chaque ligne (Départ, Arrivée) d'un classeur, calcule l'itinéraire optimal avec A*.",
         {"fichier": P}, ["fichier"], lambda a, c: excel_tools.routes(a), lambda a, c: _check_excel(a, c),
         effect="ecriture", examples=["Calcule les itinéraires du fichier livraisons.xlsx"]),
    Tool("excel_exporter", "Excel", "Exporter vers Excel",
         "Exporte le dernier résultat (comparaison, solution, tournoi, apprentissage) dans un classeur avec graphique.",
         {"fichier": P}, [], run_export, None, effect="ecriture", examples=["Exporte ça dans Excel"]),
    Tool("connaissances", "Connaissances (RAG)", "Répondre à une question",
         "Répond à une question de cours à partir de la base documentaire, avec citations.",
         {"question": P}, ["question"], run_knowledge, None, examples=["Qu'est-ce que l'élagage alpha-bêta ?"]),
    Tool("memoire_retenir", "Mémoire", "Retenir une préférence",
         "Mémorise un nom, une préférence (stratégie, agent, ville...) ou un fait.",
         {"nom": P, "fait": P, **{k: P for k in PREFERENCES}}, [], run_remember, None, effect="ecriture",
         examples=["Je préfère la stratégie UCS", "J'habite à Chicoutimi"]),
    Tool("memoire_consulter", "Mémoire", "Consulter la mémoire",
         "Affiche ce qu'AUSSI sait de l'utilisateur.", {}, [], run_recall, None,
         examples=["Que sais-tu de moi ?"]),
    Tool("memoire_oublier", "Mémoire", "Effacer la mémoire",
         "Efface la mémoire (tout, une préférence, ou les faits). Demande confirmation.",
         {"quoi": P}, [], run_forget, None, effect="destructif", examples=["Oublie tout"]),
    Tool("aide", "Système", "Aide", "Présente les capacités d'AUSSI.", {}, [], run_help, None,
         examples=["Que sais-tu faire ?"]),
)


def _check_rl(args, ctx):
    args = _check_game(args, ctx)
    if args["game"] not in ("tictactoe", "nim"):
        raise Invalid("Le Q-learning tabulaire est réservé aux petits jeux : Tic-Tac-Toe 3×3 et Nim.",
                      ["Tic-Tac-Toe", "Nim"], "game")
    if args["game"] == "tictactoe" and (args.get("params") or {}).get("rows", 3) != 3:
        raise Invalid("Seul le Tic-Tac-Toe 3×3 est assez petit pour une table Q.", ["Tic-Tac-Toe"], "game")
    return args


def _check_expr(args, ctx):
    args = _check_excel(args, ctx)
    if not args.get("expression"):
        raise NeedInfo("expression", "Quelle formule ? (ex. « Prix * Quantité »)", ["Prix * Quantité"])
    return args


def capabilities() -> dict:
    out: dict[str, list] = {}
    for t in TOOLS.values():
        out.setdefault(t.module, []).append({"outil": t.name, "label": t.label, "description": t.description,
                                             "exemples": t.examples, "effet": t.effect})
    return out


def tool_definitions() -> list[dict]:
    return [t.schema() for t in TOOLS.values()]


def validate(name: str, args: dict, ctx) -> dict:
    if name not in TOOLS:
        raise Invalid(f"Outil non autorisé : {name}.")
    tool = TOOLS[name]
    args = {k: v for k, v in (args or {}).items() if v not in (None, "", [], {}) or k in ("moves",)}
    unknown = set(args) - set(tool.properties) - {"_explicit_strategy"}
    for k in unknown:
        args.pop(k)
    if tool.validate:
        args = tool.validate(args, ctx)
    for r in tool.required:
        if r not in args or args[r] in (None, ""):
            raise NeedInfo(r, f"Il me manque : {r}.")
    return args
