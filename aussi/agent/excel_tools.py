"""Manipulation de fichiers Excel (piste 1 du projet).

Dépendance optionnelle : openpyxl (le reste d'AUSSI n'en a pas besoin). Toutes
les opérations sont confinées à un répertoire « bac à sable » (garde-fou :
aucun chemin hors de ce dossier n'est accepté) et n'écrasent jamais le fichier
source : les résultats sont écrits dans un NOUVEAU fichier « *_aussi.xlsx ».

Opérations :
  * lire        : feuilles, en-têtes, aperçu, types et statistiques par colonne ;
  * calculer    : somme / moyenne / min / max / nombre / médiane d'une colonne,
                  éventuellement groupée par une autre colonne ;
  * ajouter_colonne : nouvelle colonne = expression arithmétique sur les colonnes
                  (« Prix * Quantité ») évaluée par un mini-analyseur SÛR (pas d'eval) ;
  * itineraires : pour chaque ligne (Départ, Arrivée), AUSSI calcule l'itinéraire
                  optimal avec A* et remplit Distance / Étapes / Itinéraire ;
  * exporter    : écrit un résultat d'AUSSI (comparaison, tournoi...) dans un
                  classeur mis en forme, avec graphique.
"""

from __future__ import annotations

import ast
import operator
import os
import statistics
from pathlib import Path

from .text import fuzzy, norm

SANDBOX = Path(os.environ.get("AUSSI_FILES", Path(__file__).resolve().parents[2] / "donnees" / "fichiers"))


def _openpyxl():
    try:
        import openpyxl  # noqa: F401
        return openpyxl
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("Le module Excel nécessite openpyxl : pip install openpyxl") from e


def available() -> bool:
    try:
        _openpyxl()
        return True
    except RuntimeError:
        return False


def list_files() -> list[str]:
    SANDBOX.mkdir(parents=True, exist_ok=True)
    return sorted(p.name for p in SANDBOX.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))


def resolve(name: str) -> Path:
    """Chemin sûr dans le bac à sable ; correspondance approximative du nom."""
    if not name:
        raise ValueError("Aucun fichier précisé.")
    base = Path(name).name                       # interdit ../, chemins absolus
    if not base.lower().endswith((".xlsx", ".xlsm")):
        base += ".xlsx"
    path = (SANDBOX / base).resolve()
    if SANDBOX.resolve() not in path.parents:
        raise ValueError("Chemin refusé (hors du dossier autorisé).")
    if not path.exists():
        stems = {Path(f).stem: f for f in list_files()}
        hit = fuzzy(Path(base).stem, stems, cutoff=0.8)
        if hit:
            return SANDBOX / stems[hit]
        raise FileNotFoundError(f"Fichier introuvable : {base}. Fichiers disponibles : {', '.join(list_files()) or 'aucun'}")
    return path


def _out_path(src: Path) -> Path:
    stem = src.stem.removesuffix("_aussi")
    return src.with_name(f"{stem}_aussi.xlsx")


def _table(ws):
    rows = list(ws.iter_rows(values_only=True))
    rows = [r for r in rows if any(v is not None for v in r)]
    if not rows:
        return [], []
    headers = [str(h) if h is not None else f"col{i + 1}" for i, h in enumerate(rows[0])]
    return headers, [list(r) + [None] * (len(headers) - len(r)) for r in rows[1:]]


def _sheet(wb, sheet):
    if not sheet:
        return wb.active
    hit = fuzzy(sheet, wb.sheetnames, cutoff=0.6)
    if not hit:
        raise ValueError(f"Feuille '{sheet}' introuvable. Feuilles : {', '.join(wb.sheetnames)}")
    return wb[hit]


def _column(headers, col):
    hit = fuzzy(col, headers, cutoff=0.6)
    if hit is None:
        raise ValueError(f"Colonne '{col}' introuvable. Colonnes : {', '.join(headers)}")
    return headers.index(hit), hit


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ---------------------------------------------------------------------- #
def read(req: dict) -> dict:
    op = _openpyxl()
    path = resolve(req.get("fichier"))
    wb = op.load_workbook(path, data_only=True, read_only=True)
    ws = _sheet(wb, req.get("feuille"))
    headers, rows = _table(ws)
    cols = []
    for i, h in enumerate(headers):
        vals = [r[i] for r in rows if r[i] is not None]
        nums = [v for v in vals if _is_num(v)]
        info = {"colonne": h, "remplies": len(vals), "type": "nombre" if vals and len(nums) == len(vals) else "texte"}
        if nums and len(nums) == len(vals):
            info |= {"somme": round(sum(nums), 4), "moyenne": round(statistics.fmean(nums), 4),
                     "min": min(nums), "max": max(nums)}
        cols.append(info)
    return {"fichier": path.name, "feuilles": wb.sheetnames, "feuille": ws.title, "lignes": len(rows),
            "colonnes": headers, "apercu": [dict(zip(headers, r)) for r in rows[:8]], "profil_colonnes": cols}


AGGREGATES = {
    "somme": sum, "moyenne": statistics.fmean, "min": min, "max": max, "nombre": len,
    "mediane": statistics.median, "ecart_type": lambda v: statistics.pstdev(v) if len(v) > 1 else 0.0,
}


def compute(req: dict) -> dict:
    op = _openpyxl()
    path = resolve(req.get("fichier"))
    agg = norm(req.get("operation", "somme")).replace(" ", "_")
    agg = fuzzy(agg, AGGREGATES, cutoff=0.6) or agg
    if agg not in AGGREGATES:
        raise ValueError(f"Opération inconnue '{agg}'. Choix : {', '.join(AGGREGATES)}")
    wb = op.load_workbook(path, data_only=True, read_only=True)
    ws = _sheet(wb, req.get("feuille"))
    headers, rows = _table(ws)
    ci, cname = _column(headers, req.get("colonne"))
    groups: dict = {}
    if req.get("par"):
        gi, gname = _column(headers, req["par"])
        for r in rows:
            if _is_num(r[ci]):
                groups.setdefault(r[gi], []).append(r[ci])
        res = {str(k): round(AGGREGATES[agg](v), 4) for k, v in groups.items()}
        return {"fichier": path.name, "operation": agg, "colonne": cname, "par": gname,
                "resultat": dict(sorted(res.items(), key=lambda kv: -kv[1]))}
    vals = [r[ci] for r in rows if _is_num(r[ci])]
    if not vals:
        raise ValueError(f"La colonne '{cname}' ne contient aucun nombre.")
    return {"fichier": path.name, "operation": agg, "colonne": cname, "valeurs": len(vals),
            "resultat": round(AGGREGATES[agg](vals), 4)}


# Évaluation SÛRE d'une expression sur les colonnes (pas d'eval Python)
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _safe_eval(node, env):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body, env)
    if isinstance(node, ast.Constant) and _is_num(node.value):
        return node.value
    if isinstance(node, ast.Name):
        v = env[node.id]
        return v if _is_num(v) else 0
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.left, env), _safe_eval(node.right, env))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.operand, env))
    raise ValueError("Expression non autorisée (seulement + − × ÷ ^, nombres et noms de colonnes).")


def add_column(req: dict) -> dict:
    op = _openpyxl()
    path = resolve(req.get("fichier"))
    expr = str(req.get("expression", "")).replace("×", "*").replace("÷", "/").replace("^", "**")
    name = req.get("nom") or "Calcul"
    wb = op.load_workbook(path)
    ws = _sheet(wb, req.get("feuille"))
    headers, rows = _table(ws)
    # remplace chaque nom de colonne (le plus long d'abord, sans tenir compte
    # des accents ni de la casse) par un identifiant c<i>
    import re
    expr, ids = norm(expr), {}
    for i, h in sorted(enumerate(headers), key=lambda t: -len(t[1])):
        pattern = re.escape(norm(h))
        if re.search(pattern, expr):
            expr = re.sub(pattern, f" c{i} ", expr)
            ids[f"c{i}"] = i
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as e:
        raise ValueError(f"Expression invalide : {req.get('expression')}") from e
    unknown = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - set(ids)
    if unknown:
        raise ValueError(f"Colonnes inconnues dans l'expression. Colonnes : {', '.join(headers)}")
    col = len(headers) + 1
    ws.cell(row=1, column=col, value=name)
    values = []
    for r_idx, row in enumerate(rows, start=2):
        env = {k: row[i] for k, i in ids.items()}
        try:
            v = round(_safe_eval(tree, env), 4)
        except ZeroDivisionError:
            v = None
        ws.cell(row=r_idx, column=col, value=v)
        values.append(v)
    _style_header(ws, col)
    out = _out_path(path)
    wb.save(out)
    return {"fichier": out.name, "source": path.name, "colonne_ajoutee": name, "expression": req.get("expression"),
            "lignes": len(values), "apercu": values[:8], "telechargement": f"/fichiers/{out.name}"}


def routes(req: dict) -> dict:
    """Pour chaque ligne (Départ, Arrivée) : itinéraire optimal A* (module de recherche d'AUSSI)."""
    from .. import api
    from ..problems.navigation import CITIES
    op = _openpyxl()
    path = resolve(req.get("fichier"))
    wb = op.load_workbook(path)
    ws = _sheet(wb, req.get("feuille"))
    headers, rows = _table(ws)
    si, _ = _column(headers, req.get("colonne_depart") or "Départ")
    gi, _ = _column(headers, req.get("colonne_arrivee") or "Arrivée")
    base = len(headers)
    for j, h in enumerate(["Distance (km)", "Étapes", "Itinéraire (A*)", "Nœuds développés"], start=1):
        ws.cell(row=1, column=base + j, value=h)
        _style_header(ws, base + j)
    out_rows, total, errors = [], 0.0, 0
    for r_idx, row in enumerate(rows, start=2):
        start, goal = fuzzy(str(row[si] or ""), CITIES), fuzzy(str(row[gi] or ""), CITIES)
        if not start or not goal:
            ws.cell(row=r_idx, column=base + 3, value="ville inconnue")
            errors += 1
            continue
        res = api.solve({"problem": "navigation", "params": {"start": start, "goal": goal}, "strategy": "astar"})
        if res["found"]:
            cities = [s["view"] for s in res["steps"]]
            vals = [round(res["cost"], 1), res["depth"], " → ".join(cities), res["stats"]["expanded"]]
            total += res["cost"]
        else:
            vals = [None, None, res["message"], res["stats"]["expanded"]]
            errors += 1
        for j, v in enumerate(vals, start=1):
            ws.cell(row=r_idx, column=base + j, value=v)
        out_rows.append({"depart": start, "arrivee": goal, "distance_km": vals[0], "itineraire": vals[2]})
    ws.column_dimensions[op.utils.get_column_letter(base + 3)].width = 70
    out = _out_path(path)
    wb.save(out)
    return {"fichier": out.name, "source": path.name, "lignes": len(rows), "distance_totale_km": round(total, 1),
            "erreurs": errors, "apercu": out_rows[:10], "telechargement": f"/fichiers/{out.name}"}


def export(req: dict) -> dict:
    """Exporte des lignes (liste de dicts) dans un classeur mis en forme, avec un graphique."""
    op = _openpyxl()
    from openpyxl.chart import BarChart, Reference
    rows = req.get("lignes") or []
    if not rows:
        raise ValueError("Rien à exporter : lance d'abord une comparaison, un tournoi ou un calcul.")
    SANDBOX.mkdir(parents=True, exist_ok=True)
    name = Path(req.get("fichier") or "export_aussi.xlsx").name
    if not name.endswith(".xlsx"):
        name += ".xlsx"
    wb = op.Workbook()
    ws = wb.active
    ws.title = (req.get("titre") or "AUSSI")[:30]
    headers = list(rows[0])
    ws.append(headers)
    for r in rows:
        ws.append([r.get(h) if not isinstance(r.get(h), (dict, list)) else str(r.get(h)) for h in headers])
    for c in range(1, len(headers) + 1):
        _style_header(ws, c)
        ws.column_dimensions[op.utils.get_column_letter(c)].width = max(12, min(40, len(str(headers[c - 1])) + 4))
    chart_col = req.get("graphique")
    if chart_col in headers and len(rows) > 1:
        ci = headers.index(chart_col) + 1
        chart = BarChart()
        chart.title = f"{chart_col} par configuration"
        chart.y_axis.title = chart_col
        chart.add_data(Reference(ws, min_col=ci, min_row=1, max_row=len(rows) + 1), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(rows) + 1))
        chart.height, chart.width = 9, 18
        ws.add_chart(chart, f"{op.utils.get_column_letter(len(headers) + 2)}2")
    out = SANDBOX / name
    wb.save(out)
    return {"fichier": name, "lignes": len(rows), "colonnes": headers, "telechargement": f"/fichiers/{name}"}


def _style_header(ws, col):
    from openpyxl.styles import Alignment, Font, PatternFill
    cell = ws.cell(row=1, column=col)
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor="4F46E5")
    cell.alignment = Alignment(horizontal="center")


def create_examples():
    """Crée les classeurs d'exemple utilisés en démonstration et dans les tests."""
    op = _openpyxl()
    SANDBOX.mkdir(parents=True, exist_ok=True)
    wb = op.Workbook()
    ws = wb.active
    ws.title = "Livraisons"
    ws.append(["Client", "Départ", "Arrivée", "Colis"])
    for row in [("Boulangerie Côté", "Chicoutimi", "Québec", 12), ("Pharma Nord", "Alma", "Sherbrooke", 4),
                ("Quincaillerie Roy", "Jonquière", "Montréal", 30), ("Épicerie Gaspé", "Rimouski", "Gaspé", 8),
                ("Clinique Abitibi", "Montréal", "Rouyn-Noranda", 6), ("Fromagerie Lac", "Roberval", "Trois-Rivières", 15),
                ("Musée Côte-Nord", "Tadoussac", "Baie-Comeau", 3), ("Coop Matane", "Québec", "Matane", 21)]:
        ws.append(row)
    for c in range(1, 5):
        _style_header(ws, c)
    wb.save(SANDBOX / "livraisons.xlsx")

    wb = op.Workbook()
    ws = wb.active
    ws.title = "Ventes"
    ws.append(["Mois", "Région", "Produit", "Prix", "Quantité"])
    import random
    rng = random.Random(8)
    for m in ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin"]:
        for reg in ["Saguenay", "Québec", "Montréal"]:
            for prod, price in [("Bleuets", 6.5), ("Sirop d'érable", 12.0), ("Fromage", 9.25)]:
                ws.append([m, reg, prod, price, rng.randint(20, 200)])
    for c in range(1, 6):
        _style_header(ws, c)
    wb.save(SANDBOX / "ventes.xlsx")
    return list_files()
