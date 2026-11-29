"""Expériences du projet final -> resultats/projet/

  1. Évaluation de l'orchestrateur (jeu de développement + jeu de test) et
     ablation règles / neuronal / neurosymbolique  -> ablation.csv, evaluation_*.csv
  2. Courbes d'apprentissage du Q-learning (Tic-Tac-Toe, Nim)  -> rl_*.csv
  3. Entraînement du MLP (pertes, précision)  -> mlp.csv
  4. Latence de bout en bout par outil (scénario de démonstration)  -> latences.csv
  5. Figures (si matplotlib est installé)  -> figures/*.png
  6. Synthèse  -> RESULTATS_PROJET.md
"""

from __future__ import annotations

import csv
import statistics
import time
from pathlib import Path

SCENARIO = [
    "Trouve le chemin le plus court de Chicoutimi à Gaspé", "et avec BFS ?", "Compare les stratégies sur le taquin moyen",
    "Exporte ça dans Excel", "Résous 5x - 7 = 2x + 8", "Avec 3 3 8 8 fais 24", "Tours de Hanoï à 7 disques",
    "L'heuristique vol_oiseau_x2 est-elle admissible ?", "Joue au morpion contre moi", "5",
    "Quel est le meilleur coup au Puissance 4 après 4 4 3 ?", "Qu'est-ce que l'élagage alpha-bêta ?",
    "Calcule les itinéraires du fichier livraisons.xlsx", "Somme des quantités par région dans ventes.xlsx",
    "Je préfère la stratégie UCS", "Que sais-tu de moi ?", "Quelle est la météo demain ?",
]


def _write(path: Path, rows: list[dict]):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(out_dir: str = "resultats/projet"):
    import os
    import tempfile
    out = Path(out_dir)
    (out / "figures").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("AUSSI_HOME", tempfile.mkdtemp())       # n'écrit pas dans la mémoire de l'utilisateur

    from . import evaluation, excel_tools, nlu_neural
    if excel_tools.available():
        excel_tools.create_examples()

    print("1/4 Évaluation de l'orchestrateur (ablation)...")
    summary = evaluation.main(out_dir=str(out), verbose=False)

    print("2/4 Courbes d'apprentissage Q-learning...")
    from ..core.rl import QLearner
    from ..games.nim import Nim
    from ..games.tictactoe import TicTacToe
    rl = {}
    for name, game, eps in (("morpion", TicTacToe(), 60_000), ("nim", Nim((3, 4, 5)), 20_000)):
        learner = QLearner(seed=0)
        rep = learner.train(game, eps, eval_every=eps // 12, eval_games=400)
        rl[name] = rep
        _write(out / f"rl_{name}.csv", [{"episode": c["episode"], "victoires": c["victoires"], "nulles": c["nulles"],
                                         "defaites": c["defaites"]} for c in rep.curve])
        print(f"   {name}: {rep.states} états, {rep.time_s:.1f} s, dernier point {rep.curve[-1]}")

    print("3/4 MLP d'intentions...")
    model = nlu_neural.model()
    info = model.info if model else {}
    _write(out / "mlp.csv", [{"epoque": i + 1, "perte": l} for i, l in enumerate(info.get("pertes", []))])

    print("4/4 Latence de bout en bout (scénario de démonstration)...")
    from .orchestrator import Orchestrator
    orch = Orchestrator(llm=None)
    lat = []
    for msg in SCENARIO:
        t0 = time.perf_counter()
        r = orch.handle(msg, "bench")
        lat.append({"message": msg, "outil": (r.get("decision") or {}).get("outil") or r.get("statut"),
                    "statut": r.get("statut"), "latence_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "comprehension_ms": next((t["ms"] for t in r["trace"] if t["etape"] == "Compréhension"), None)})
    _write(out / "latences.csv", lat)

    figures(out, summary, rl, info, lat)
    report(out, summary, rl, info, lat)
    print(f"Résultats écrits dans {out}/")


def figures(out, summary, rl, info, lat):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("   (matplotlib absent : pas de figures)")
        return
    plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans"})
    colors = {"regles": "#0891b2", "neuronal": "#a855f7", "neurosymbolique": "#4f46e5", "neurosymbolique+llm": "#e11d48"}
    labels = {"regles": "Règles seules", "neuronal": "MLP seul", "neurosymbolique": "Neurosymbolique", "neurosymbolique+llm": "+ LLM"}

    # 1. ablation : correctes / clarifications / erronées, dev et test
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, jeu in zip(axes, ("dev", "test")):
        rows = [s for s in summary if s["jeu"] == jeu]
        x = range(len(rows))
        c = [100 * s["correctes"] / s["cas"] for s in rows]
        q = [100 * s["clarifications"] / s["cas"] for s in rows]
        e = [100 * s["erronees"] / s["cas"] for s in rows]
        ax.bar(x, c, color=[colors[s["config"]] for s in rows], label="correctes")
        ax.bar(x, q, bottom=c, color="#fbbf24", label="clarification")
        ax.bar(x, e, bottom=[a + b for a, b in zip(c, q)], color="#ef4444", label="erronées")
        for i, s in enumerate(rows):
            ax.text(i, c[i] / 2, f"{c[i]:.0f} %", ha="center", color="white", fontweight="bold")
            ax.text(i, 101, f"err. {e[i]:.1f} %", ha="center", fontsize=9, color="#b91c1c")
        ax.set_xticks(list(x), [labels[s["config"]] for s in rows])
        ax.set_title(f"Jeu {'de développement' if jeu == 'dev' else 'de TEST (jamais vu)'} — {rows[0]['cas']} demandes")
        ax.set_ylim(0, 110)
    axes[0].set_ylabel("% des demandes")
    axes[1].legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "figures" / "ablation.png", dpi=170)
    plt.close(fig)

    # 2. courbes RL
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    for ax, (name, rep) in zip(axes, rl.items()):
        ep = [c["episode"] for c in rep.curve]
        n = sum(rep.curve[0][k] for k in ("victoires", "nulles", "defaites"))
        for key, col, lab in (("victoires", "#16a34a", "victoires"), ("nulles", "#94a3b8", "nulles"), ("defaites", "#dc2626", "défaites")):
            ax.plot(ep, [100 * c[key] / n for c in rep.curve], marker="o", ms=3.5, color=col, label=lab, lw=2)
        ax.set_title(f"Q-learning au {'Tic-Tac-Toe' if name == 'morpion' else 'Nim (3 4 5)'} — contre un joueur aléatoire")
        ax.set_xlabel("parties d'auto-apprentissage")
        ax.set_ylabel("% des parties")
        ax.legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "figures" / "rl_courbes.png", dpi=170)
    plt.close(fig)

    # 3. perte du MLP
    if info.get("pertes"):
        fig, ax = plt.subplots(figsize=(5.5, 3.4))
        ax.plot(range(1, len(info["pertes"]) + 1), info["pertes"], color="#a855f7", lw=2.5, marker="o", ms=3)
        ax.set_yscale("log")
        ax.set_xlabel("époque")
        ax.set_ylabel("entropie croisée (log)")
        ax.set_title("Entraînement du MLP d'intentions")
        fig.tight_layout()
        fig.savefig(out / "figures" / "mlp_perte.png", dpi=170)
        plt.close(fig)

    # 4. latences
    fig, ax = plt.subplots(figsize=(10, 4.4))
    labs = [r["message"][:38] + ("…" if len(r["message"]) > 38 else "") for r in lat]
    vals = [r["latence_ms"] for r in lat]
    ax.barh(range(len(lat)), vals, color="#4f46e5")
    ax.set_yticks(range(len(lat)), labs, fontsize=8.5)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlabel("latence de bout en bout (ms, échelle log)")
    ax.set_title("Latence par demande (compréhension + validation + exécution + présentation)")
    for i, v in enumerate(vals):
        ax.text(v * 1.08, i, f"{v:.0f} ms", va="center", fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "latences.png", dpi=170)
    plt.close(fig)


def report(out, summary, rl, info, lat):
    lines = ["# Résultats du projet final (générés par `python -m aussi experiences-projet`)", "",
             "## Orchestrateur : ablation", "",
             "| Jeu | Configuration | Cas | Correctes | Clarifications | Erronées | Précision | Taux d'erreur | Sûreté | Suivis | Latence moy. (ms) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in summary:
        lines.append(f"| {s['jeu']} | {s['config']} | {s['cas']} | {s['correctes']} | {s['clarifications']} | {s['erronees']} | "
                     f"{s['precision']:.1%} | {s['taux_erreur']:.1%} | {s['surete']:.1%} | {s['suivis_corrects']} | {s['latence_moy_ms']} |")
    lines += ["", "Sûreté = décisions correctes + clarifications (aucune action erronée exécutée).", "",
              "## MLP d'intentions", "",
              f"{info.get('parametres', '?')} paramètres, {info.get('exemples', '?')} exemples synthétiques, "
              f"précision sur la validation synthétique : {info.get('precision_validation')}, entraînement {info.get('temps_s')} s.", "",
              "## Q-learning", ""]
    for name, rep in rl.items():
        lines.append(f"- {name} : {rep.episodes} parties en {rep.time_s:.1f} s, {rep.states} états ; "
                     f"début {rep.curve[0]} → fin {rep.curve[-1]} (sur {sum(rep.curve[0][k] for k in ('victoires', 'nulles', 'defaites'))} parties contre l'aléatoire)")
    lines += ["", "## Latence de bout en bout", "", "| Demande | Outil | Statut | Latence (ms) |", "|---|---|---|---|"]
    lines += [f"| {r['message']} | {r['outil']} | {r['statut']} | {r['latence_ms']} |" for r in lat]
    med = statistics.median(r["latence_ms"] for r in lat)
    lines += ["", f"Latence médiane : {med:.0f} ms."]
    (out / "RESULTATS_PROJET.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
