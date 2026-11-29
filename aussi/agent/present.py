"""Présentation : résultat brut d'un outil -> phrase compréhensible + « carte ».

Les phrases sont produites par des gabarits déterministes (aucune
hallucination possible sur les chiffres) ; la carte contient les données
structurées que l'interface dessine (carte routière, grille, taquin, plateau
de jeu, tableau, courbe, fichier à télécharger...).
"""

from __future__ import annotations

from .. import api


def _n(x) -> str:
    if isinstance(x, float) and not x.is_integer():
        return f"{x:,.1f}".replace(",", " ").replace(".", ",")
    return f"{int(x):,}".replace(",", " ")


STRAT = {"astar": "A*", "bfs": "BFS", "ucs": "UCS", "greedy": "Greedy", "dfs": "DFS", "wastar": "A* pondéré"}


def frames(game_name: str, params: dict | None, moves: list[str]) -> list:
    """Cases (ou tas) après chaque demi-coup : l'interface rejoue la partie."""
    from .. import game_api
    game = game_api.build_game(game_name, params)
    s = game.initial_state()
    out = [_cells(s)]
    for m in moves:
        s = game.result(s, game.parse_action(s, str(m)))
        out.append(_cells(s))
    return out


def _cells(s):
    if hasattr(s, "cells"):
        return list(s.cells)
    return list(getattr(s, "piles", []))


def _dims(game_name, params):
    from .. import game_api
    g = game_api.build_game(game_name, params)
    return {"rows": getattr(g, "rows", getattr(g, "n", None)), "cols": getattr(g, "cols", getattr(g, "n", None))}


def _ms(s) -> str:
    return f"{s * 1000:.1f} ms" if s < 1 else f"{s:.2f} s"


def solve(res: dict, args: dict) -> tuple[str, dict, list[str]]:
    st, meta = res["stats"], res.get("meta") or {}
    prob = args["problem"]
    strat = res["strategy"]
    if res["status"] == "succes":
        if prob == "navigation":
            cities = [s["view"] for s in res["steps"]]
            head = f"**{_n(res['cost'])} km** de {cities[0]} à {cities[-1]} en passant par {len(cities) - 2} ville(s)"
        elif prob == "equation":
            head = f"**{res['final']}** en {res['depth']} transformation(s)"
        elif prob == "arithmetique":
            head = f"**{res.get('expression', res['final'])}**"
        elif prob == "hanoi":
            head = f"Tour déplacée en **{res['depth']} coups**"
        elif prob == "npuzzle":
            head = f"Taquin résolu en **{res['depth']} coups**"
        else:
            head = f"Chemin trouvé : coût **{_n(res['cost'])}**, {res['depth']} pas"
        h = f", h = {res['heuristic']}" if res["heuristic"] and res["heuristic"] != "None" else ""
        text = (f"{head}. {strat} ({res['mode']}-search{h}) a développé "
                f"{_n(st['expanded'])} nœuds en {_ms(st['time_s'])}.")
        optimal = strat in ("A*", "UCS") and res["heuristic"] not in ("vol_oiseau_x2", "manhattan_naif", "ecart_cible", "defauts")
        if optimal:
            text += " La solution est optimale."
    elif res["status"] == "echec":
        text = f"Aucune solution : {res['message']}"
    else:
        text = f"Arrêt de travail : {res['message']}"
    card = {"type": "solution", "problem": prob, "status": res["status"], "title": res["problem"],
            "strategy": strat, "mode": res["mode"], "heuristic": res["heuristic"], "cost": res["cost"],
            "depth": res["depth"], "stats": st, "steps": res.get("steps") or [], "meta": meta,
            "initial": res.get("initial"), "final": res.get("final"), "expression": res.get("expression")}
    if prob == "navigation" and meta.get("type") == "map":
        card["meta"] = {**meta, "cities": {k: list(v) for k, v in meta["cities"].items()}}
    sugg = ["Et avec BFS ?", "Compare les stratégies sur ce problème", "Exporte ça dans Excel"]
    if prob in ("npuzzle", "hanoi", "navigation"):
        sugg.insert(1, "Est-ce que l'heuristique est admissible ?")
    return text, card, sugg


def compare(res: dict, args: dict):
    rows = res["rows"]
    ok = [r for r in rows if r["status"] == "succes"]
    best_cost = min((r["cost"] for r in ok), default=None)
    optimal = [r for r in ok if abs(r["cost"] - best_cost) < 1e-9] if ok else []
    fastest = min(optimal, key=lambda r: r["expanded"]) if optimal else None
    text = f"Comparaison sur {res['problem']} (h = {res['heuristic']}). "
    if fastest:
        text += (f"Coût optimal : **{_n(best_cost)}**. La configuration optimale la plus économe est "
                 f"**{STRAT.get(fastest['strategy'], fastest['strategy'])} en {fastest['mode']}-search** ({_n(fastest['expanded'])} nœuds développés).")
        bad = [r for r in ok if r["cost"] > best_cost + 1e-9]
        if bad:
            names = sorted({STRAT.get(r['strategy'], r['strategy']) for r in bad})
            text += f" {', '.join(names)} {'trouvent' if len(names) > 1 else 'trouve'} une solution non optimale."
    stopped = [r for r in rows if r["status"] == "arret"]
    if stopped:
        text += f" {len(stopped)} configuration(s) ont atteint une limite (arrêt de travail)."
    return text, {"type": "compare", "title": res["problem"], "heuristic": res["heuristic"], "rows": rows,
                  "best_cost": best_cost}, ["Exporte ça dans Excel", "Résous-le avec A*"]


def check(res: dict, args: dict):
    adm, cons = res["admissible_sur_chemin_optimal"], res["consistante"]
    verdict = ("admissible et consistante" if adm and cons else "admissible mais NON consistante" if adm
               else "NON admissible")
    text = (f"L'heuristique **{res['heuristique']}** est **{verdict}** "
            f"({_n(res['etats_examines'])} états, {_n(res['arcs_examines'])} arcs examinés"
            f"{', exhaustif' if res['exhaustif'] else ', échantillon'}). {res['conclusion']}")
    return text, {"type": "check", **res}, ["Compare les stratégies sur ce problème"]


def game_state(res: dict, args: dict, ctx):
    pos = res["position"]
    parts = []
    if res.get("message"):
        parts.append(res["message"])
    if res.get("coup_humain"):
        parts.append(f"Tu joues **{res['coup_humain']}**.")
    if res.get("reponse_ia"):
        d = res["reponse_ia"]
        parts.append(f"AUSSI ({d['agent']}) répond **{d['action_str']}** après {_ms(d['time_s'])} de réflexion.")
    if pos["terminal"]:
        parts.append(f"Partie terminée : **{pos['issue']}**.")
    else:
        parts.append(f"À toi ({pos['humain']}) : clique sur une case ou écris ton coup.")
    card = {"type": "board", **pos, "decision": res.get("reponse_ia")}
    sugg = ["Quel est le meilleur coup ?", "Nouvelle partie"] if not pos["terminal"] else ["Nouvelle partie", "Que sais-tu de moi ?"]
    return " ".join(parts), card, sugg


def decide(res: dict, args: dict):
    d = res["decision"]
    det = d["details"]
    if "profondeur_terminee" in det:
        why = f"profondeur {det['profondeur_terminee']} atteinte, {_n(det['noeuds'])} nœuds"
    elif "simulations" in det:
        why = f"{_n(det['simulations'])} simulations"
    else:
        why = "politique apprise"
    text = f"Meilleur coup pour {d['player']} : **{d['action_str']}** ({res['agent']} — {why}, {_ms(d['time_s'])})."
    moves = args.get("moves") or []
    fr = frames(args["game"], args.get("params"), moves + [d["action_str"]])
    return text, {"type": "decision", "position": res["position"], "apres": res["apres"], "decision": d,
                  "game": args["game"], "moves": moves, "cells": fr[-2], "cells_apres": fr[-1],
                  "dims": _dims(args["game"], args.get("params"))}, ["Joue contre moi à ce jeu"]


def match(res: dict, args: dict):
    agents = res["agents"]
    text = (f"{res['jeu']} : {' contre '.join(f'{p} = {a}' for p, a in agents.items())}. "
            f"Résultat : **{res['issue']}** en {res['demi_coups']} demi-coups.")
    return text, {"type": "match", **res, "game": args["game"], "frames": frames(args["game"], args.get("params"), res["coups"]),
                  "dims": _dims(args["game"], args.get("params"))}, ["Lance un tournoi de 10 parties", "Exporte ça dans Excel"]


def tournament(res: dict, args: dict):
    sc = res["score"]
    text = (f"Tournoi de {res['parties']} parties ({res['jeu']}) : A = {res['A']} → **{sc['A']} victoire(s)**, "
            f"B = {res['B']} → **{sc['B']}**, nulles : {sc['nulle']}.")
    return text, {"type": "tournament", **res}, ["Exporte ça dans Excel"]


def train(res: dict, args: dict):
    last = res["courbe"][-1] if res["courbe"] else {}
    first = res["courbe"][0] if res["courbe"] else {}
    vs = res["contre_minimax"]
    text = (f"Agent Q-learning entraîné sur **{_n(res['episodes'])} parties** contre lui-même en {res['temps_s']} s "
            f"({_n(res['etats'])} états appris). Contre un joueur aléatoire : défaites "
            f"{first.get('defaites', '?')} → **{last.get('defaites', '?')}** sur 200 parties. "
            f"Contre Minimax parfait : {vs[0]} en commençant, {vs[1]} en second.")
    return text, {"type": "rl", **res}, ["Joue au morpion contre moi avec le Q-learning", "Exporte ça dans Excel"]


def excel(tool: str, res: dict, args: dict):
    if tool == "excel_lire":
        nums = [c for c in res["profil_colonnes"] if c["type"] == "nombre"]
        text = (f"**{res['fichier']}** (feuille {res['feuille']}) : {res['lignes']} lignes, colonnes "
                f"{', '.join(res['colonnes'])}.")
        if nums:
            text += " Colonnes numériques : " + ", ".join(f"{c['colonne']} (somme {_n(c['somme'])})" for c in nums) + "."
        return text, {"type": "excel_table", **res}, [f"Moyenne des {nums[0]['colonne'].lower()} dans {res['fichier']}" if nums else "Aide"]
    if tool == "excel_calculer":
        r = res["resultat"]
        if isinstance(r, dict):
            top = list(r.items())[:3]
            text = (f"{res['operation'].capitalize()} de **{res['colonne']}** par {res['par']} : "
                    + ", ".join(f"{k} = **{_n(v)}**" for k, v in top) + (" ..." if len(r) > 3 else "."))
        else:
            text = f"{res['operation'].capitalize()} de **{res['colonne']}** sur {res['valeurs']} valeurs : **{_n(r)}**."
        return text, {"type": "excel_calc", **res}, ["Exporte ça dans Excel"]
    if tool == "excel_colonne":
        text = f"Colonne **{res['colonne_ajoutee']}** = {res['expression']} ajoutée sur {res['lignes']} lignes → {res['fichier']}."
        return text, {"type": "file", **res}, []
    if tool == "excel_itineraires":
        errors = f", {res['erreurs']} erreur(s)" if res["erreurs"] else ""
        text = (f"{res['lignes']} itinéraires calculés avec A* : **{_n(res['distance_totale_km'])} km** au total"
                f"{errors}. Résultat dans {res['fichier']}.")
        return text, {"type": "routes_file", **res}, []
    text = f"Export terminé : **{res['fichier']}** ({res['lignes']} lignes)."
    return text, {"type": "file", **res}, []


def knowledge(res: dict, args: dict):
    return res["reponse"], {"type": "rag", **res}, ["Qu'est-ce qu'une heuristique consistante ?"]


def memory_card(tool: str, res: dict, args: dict, ctx):
    if tool == "memoire_retenir":
        text = "C'est noté : " + " ; ".join(res["retenu"]) + ". Je m'en servirai par défaut."
        return text, {"type": "memory", **res["memoire"]}, ["Que sais-tu de moi ?"]
    if tool == "memoire_oublier":
        return f"J'ai effacé {res['oublie']}.", {"type": "memory", **ctx.memory.snapshot()}, []
    m = res["memoire"]
    prefs = ", ".join(f"{k} = {v}" for k, v in m["preferences"].items()) or "aucune"
    st = m["statistiques"]
    p = st["parties"]
    name = m["profil"].get("nom")
    text = (f"{'Tu es ' + name + '. ' if name else ''}Préférences : {prefs}. {len(m['faits'])} fait(s) mémorisé(s). "
            f"{st['requetes']} requête(s), parties : {p['gagnees']} gagnée(s), {p['perdues']} perdue(s), {p['nulles']} nulle(s).")
    return text, {"type": "memory", **m}, ["Oublie tout"]


def help_card(res: dict):
    text = ("Je suis **AUSSI**, un agent qui comprend tes demandes en français et choisit le bon module : "
            "recherche (A*, BFS, UCS...), jeux (Minimax, MCTS), apprentissage par renforcement, Excel, "
            "questions de cours (RAG) et mémoire. Quelques idées :")
    return text, {"type": "help", **res}, ["Trouve le chemin le plus court de Chicoutimi à Gaspé",
                                           "Joue au Puissance 4 contre moi", "Qu'est-ce que l'élagage alpha-bêta ?"]


def render(tool: str, res: dict, args: dict, ctx):
    if tool == "resoudre":
        return solve(res, args)
    if tool == "comparer":
        return compare(res, args)
    if tool == "verifier_heuristique":
        return check(res, args)
    if tool in ("partie_demarrer", "partie_jouer"):
        return game_state(res, args, ctx)
    if tool == "jeu_conseil":
        return decide(res, args)
    if tool == "jeu_match":
        return match(res, args)
    if tool == "jeu_tournoi":
        return tournament(res, args)
    if tool == "rl_entrainer":
        return train(res, args)
    if tool.startswith("excel_"):
        return excel(tool, res, args)
    if tool == "connaissances":
        return knowledge(res, args)
    if tool.startswith("memoire_"):
        return memory_card(tool, res, args, ctx)
    if tool == "aide":
        return help_card(res)
    return str(res), {"type": "json", "data": res}, []


def problem_label(name: str) -> str:
    return api.PROBLEMS.get(name, {}).get("label", name)
