"""Compréhension NEURONALE : perceptron multicouche (MLP) à deux têtes.

Entrée : sac de n-grammes de caractères (3 à 5) et de mots (1 à 2), hachés
dans un vecteur de 4 096 dimensions puis normalisés (L2). Les n-grammes de
caractères rendent le modèle robuste aux fautes de frappe, aux accents
manquants et aux reformulations jamais vues par les règles.

Architecture : 4096 → 96 (ReLU, dropout 0,2) → deux têtes softmax :
  * intention (21 classes, cf. nlu_rules.INTENTS) ;
  * domaine   (12 classes : 6 problèmes, 4 jeux, excel, aucun).
Entraînement : Adam, entropie croisée, 12 époques, sur un corpus SYNTHÉTIQUE
généré à partir de gabarits de phrases (≈ 6 000 exemples, avec bruit :
fautes de frappe, accents retirés, majuscules). Aucune donnée externe.

Le modèle est petit (≈ 400 k paramètres), s'entraîne en quelques secondes au
premier usage puis est mis en cache dans ~/.aussi/nlu_mlp.npz. Il ne voit
qu'une phrase : le contexte de conversation reste géré symboliquement.

Dépendance optionnelle : numpy. Sans numpy, AUSSI fonctionne avec la seule
couche symbolique (dégradation contrôlée).
"""

from __future__ import annotations

import hashlib
import random
import re
import time
from pathlib import Path

from .memory import HOME
from .nlu_rules import DOMAINS, INTENTS
from .text import norm

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

DIM = 4096
HIDDEN = 96
MODEL_PATH = HOME / "nlu_mlp.npz"
VERSION = 4          # à incrémenter quand le corpus ou l'architecture changent


def available() -> bool:
    return np is not None


# ---------------------------------------------------------------------- #
# Caractéristiques
# ---------------------------------------------------------------------- #
def _h(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=4).digest(), "little") % DIM


def features(text: str):
    t = norm(text)
    padded = f" {t} "
    idx = []
    for n in (3, 4, 5):
        idx += [_h(f"c{n}:{padded[i:i + n]}") for i in range(len(padded) - n + 1)]
    words = re.findall(r"[a-z0-9*]+", t)
    idx += [_h(f"w:{w}") for w in words]
    idx += [_h(f"b:{a}_{b}") for a, b in zip(words, words[1:])]
    v = np.zeros(DIM, dtype=np.float32)
    for i in idx:
        v[i] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v


# ---------------------------------------------------------------------- #
# Corpus synthétique
# ---------------------------------------------------------------------- #
CITIES = ["Chicoutimi", "Montréal", "Québec", "Alma", "Sherbrooke", "Gaspé", "Rimouski", "Trois-Rivières",
          "Jonquière", "Matane", "Tadoussac", "Gatineau", "Roberval", "La Tuque", "Val-d'Or"]
STRATS = ["A*", "BFS", "UCS", "glouton", "la recherche en largeur", "coût uniforme", "A étoile", "greedy", "DFS"]
G = {"tictactoe": ["morpion", "tic-tac-toe", "tic tac toe"], "puissance4": ["puissance 4", "puissance quatre", "connect four"],
     "nim": ["nim", "jeu des allumettes"], "othello": ["othello", "reversi"]}
AG = ["minimax", "MCTS", "alpha-bêta", "Monte Carlo", "l'agent aléatoire", "q-learning"]
FILES = ["ventes.xlsx", "livraisons.xlsx", "budget.xlsx", "notes.xlsx", "le fichier ventes", "mon classeur"]
COLS = ["quantités", "prix", "montant", "notes", "colis", "salaire", "chiffre d'affaires"]

T = {
    ("resoudre", "navigation"): ["trouve le chemin le plus court de {c1} à {c2}", "itinéraire de {c1} à {c2}",
        "comment aller de {c1} à {c2}", "je dois me rendre à {c2} depuis {c1}", "route la plus rapide entre {c1} et {c2}",
        "quelle est la distance entre {c1} et {c2}", "calcule le trajet {c1} {c2} avec {s}", "{c1} vers {c2} svp",
        "meilleur chemin pour aller à {c2} en partant de {c1}", "plus court trajet {c1} → {c2}",
        "j'ai besoin d'un itinéraire de {c1} jusqu'à {c2}", "combien de km de {c1} à {c2}"],
    ("resoudre", "labyrinthe"): ["résous le labyrinthe {lv}", "trouve la sortie du labyrinthe", "sors du labyrinthe {lv} avec {s}",
        "chemin dans le labyrinthe {lv}", "résoudre le labyrinthe avec portails", "labyrinthe {lv} en {s}",
        "trouve un chemin dans le dédale", "aide moi à traverser le labyrinthe"],
    ("resoudre", "npuzzle"): ["résous le taquin {lv}", "résous le 8-puzzle {lv}", "remets les tuiles du taquin en ordre",
        "taquin {lv} avec {s}", "résoudre le 15-puzzle", "solution du taquin 1 2 3 4 5 6 0 7 8",
        "combien de coups pour le taquin {lv}", "range le puzzle {lv}"],
    ("resoudre", "arithmetique"): ["avec {n1} {n2} {n3} {n4} fais 24", "jeu du 24 avec {n1} {n2} {n3} {n4}",
        "comment obtenir {t} avec {n1} {n2} {n3} {n4} {n5}", "le compte est bon : {n1} {n2} {n3} {n4} {n5} cible {t}",
        "combine {n1} {n2} {n3} {n4} pour atteindre 24", "fais {t} avec les nombres {n1}, {n2}, {n3} et {n4}"],
    ("resoudre", "equation"): ["résous {e}", "résous l'équation {e}", "trouve x dans {e}", "{e}", "que vaut x si {e}",
        "isole x : {e}", "solution de {e} étape par étape", "aide moi avec l'équation {e}"],
    ("resoudre", "hanoi"): ["résous les tours de Hanoï à {k} disques", "tours de hanoi {k} disques", "hanoï avec {k} disques et 4 tiges",
        "déplace la tour de Hanoï", "combien de coups pour Hanoï à {k} disques", "résoudre hanoi"],
    ("comparer", "*P"): ["compare les stratégies sur {p}", "quelle stratégie est la meilleure pour {p}",
        "compare BFS, UCS, glouton et A* sur {p}", "comparatif des algorithmes de recherche sur {p}",
        "benchmark des stratégies pour {p}", "fais un comparatif sur {p}", "quel algorithme choisir pour {p}"],
    ("verifier_heuristique", "*P"): ["l'heuristique {h} est-elle admissible", "vérifie l'heuristique {h} sur {p}",
        "est-ce que {h} est consistante", "{h} surestime-t-elle le coût", "teste si {h} est admissible pour {p}",
        "l'heuristique de {p} est-elle monotone"],
    ("partie_demarrer", "*G"): ["joue au {g} contre moi", "on fait une partie de {g}", "je veux jouer au {g}",
        "nouvelle partie de {g} contre {a}", "défie moi au {g}", "jouons au {g} niveau {d}", "lance une partie de {g}",
        "fais une partie de {g} avec moi, tu commences", "j'ai envie de jouer au {g}"],
    ("jeu_conseil", "*G"): ["quel est le meilleur coup au {g} après 4 4 3", "que dois-je jouer au {g}", "conseille moi un coup au {g}",
        "meilleur coup au {g} après les coups 5 1", "quel coup jouer au {g} dans cette position", "suggère un coup au {g}"],
    ("jeu_match", "*G"): ["fais jouer {a} contre {a2} au {g}", "match {a} contre {a2} au {g}", "{a} vs {a2} au {g}",
        "duel entre {a} et {a2} au {g}", "qui gagne entre {a} et {a2} au {g}", "fais s'affronter {a} et {a2} à {g}"],
    ("jeu_tournoi", "*G"): ["tournoi de 10 parties {a} contre {a2} au {g}", "organise un tournoi au {g}",
        "série de parties entre {a} et {a2} au {g}", "lance un tournoi de {g}", "tournoi {a} {a2} {g} 6 parties"],
    ("rl_entrainer", "tictactoe"): ["entraîne l'agent q-learning au morpion", "apprends à jouer au morpion par renforcement",
        "lance l'apprentissage par renforcement sur le tic-tac-toe", "entraînement self-play au morpion 50000 parties",
        "montre la courbe d'apprentissage du q-learning au morpion"],
    ("rl_entrainer", "nim"): ["entraîne le q-learning au nim", "apprends le nim par renforcement", "apprentissage du nim en self-play"],
    ("excel_lire", "excel"): ["que contient {f}", "ouvre {f}", "montre moi {f}", "lis le fichier {f}", "aperçu de {f}",
        "quelles sont les colonnes de {f}", "résume le fichier {f}", "décris le classeur {f}"],
    ("excel_calculer", "excel"): ["somme des {col} dans {f}", "moyenne des {col} de {f}", "total des {col} par région dans {f}",
        "calcule le maximum des {col} dans {f}", "quel est le {col} moyen dans {f}", "additionne la colonne {col} de {f}",
        "médiane des {col} dans {f}", "minimum de {col} dans {f}"],
    ("excel_colonne", "excel"): ["ajoute une colonne Total = Prix * Quantité dans {f}", "crée une colonne marge = prix - cout dans {f}",
        "nouvelle colonne TVA = montant * 0.15 dans {f}", "ajoute une colonne calculée dans {f}"],
    ("excel_itineraires", "excel"): ["calcule les itinéraires du fichier {f}", "remplis les distances de livraisons.xlsx",
        "pour chaque ligne de livraisons.xlsx trouve le trajet", "calcule les trajets du classeur livraisons",
        "optimise les livraisons du fichier livraisons.xlsx"],
    ("excel_exporter", "aucun"): ["exporte ça dans excel", "exporte le résultat", "sauvegarde dans excel",
        "enregistre ce tableau en excel", "je veux le résultat en xlsx", "exporter vers excel", "télécharger le résultat en excel"],
    ("connaissances", "aucun"): ["qu'est-ce que l'élagage alpha-bêta", "c'est quoi une heuristique admissible", "explique A*",
        "comment fonctionne MCTS", "pourquoi A* est optimal", "différence entre tree search et graph search",
        "qu'est-ce que le q-learning", "définition de la consistance", "à quoi sert l'approfondissement itératif",
        "explique moi la recherche en largeur", "c'est quoi le neurosymbolique", "qu'est-ce qu'un RAG",
        "pourquoi utiliser une fonction d'évaluation", "parle moi de minimax", "que veut dire UCB1"],
    ("memoire_retenir", "aucun"): ["je préfère la stratégie {s}", "je m'appelle Melvin", "appelle moi Doriane",
        "j'habite à {c1}", "retiens que je prépare un examen", "souviens toi que j'aime les labyrinthes",
        "par défaut utilise {s}", "je préfère jouer contre {a}", "mon nom est Germain", "mémorise que mon cours est 8INF878"],
    ("memoire_consulter", "aucun"): ["que sais-tu de moi", "qu'as-tu retenu", "montre mes préférences", "affiche ma mémoire",
        "te souviens-tu de moi", "quel est mon profil", "mes statistiques"],
    ("memoire_oublier", "aucun"): ["oublie tout", "efface ma mémoire", "oublie mes préférences", "réinitialise ma mémoire",
        "supprime mes données", "oublie ce que je t'ai dit"],
    ("aide", "aucun"): ["aide", "que sais-tu faire", "que peux-tu faire", "quelles sont tes capacités", "help",
        "comment t'utiliser", "montre moi des exemples", "liste tes fonctionnalités"],
    ("salutation", "aucun"): ["bonjour", "salut", "bonsoir AUSSI", "merci", "merci beaucoup", "hello", "coucou", "salut ça va"],
    ("hors_domaine", "aucun"): ["quelle est la météo demain", "raconte moi une blague", "qui a gagné le match hier",
        "commande une pizza", "écris un poème", "quel est le prix du bitcoin", "traduis ce texte en anglais",
        "réserve un vol pour Paris", "quelle heure est-il", "recette des crêpes", "envoie un courriel à mon prof"],
}
PROBLEM_NAMES = {"navigation": ["la navigation de Chicoutimi à Montréal", "l'itinéraire Alma Sherbrooke"],
                 "labyrinthe": ["le labyrinthe complexe", "le labyrinthe moyen"], "npuzzle": ["le taquin moyen", "le 8-puzzle difficile"],
                 "arithmetique": ["le jeu du 24", "le compte est bon"], "equation": ["l'équation 5x-7=2x+8"],
                 "hanoi": ["les tours de Hanoï", "hanoï à 5 disques"]}
HEURS = {"navigation": ["vol_oiseau_x2", "vol d'oiseau"], "labyrinthe": ["manhattan", "octile"], "npuzzle": ["manhattan", "mal placées"],
         "arithmetique": ["ecart_cible"], "equation": ["defauts"], "hanoi": ["plus_grand_mal_place"]}


def _noise(s: str, rng: random.Random) -> str:
    r = rng.random()
    if r < 0.15 and len(s) > 6:                      # suppression d'une lettre
        i = rng.randrange(1, len(s) - 1)
        s = s[:i] + s[i + 1:]
    elif r < 0.25 and len(s) > 6:                    # inversion de deux lettres
        i = rng.randrange(1, len(s) - 2)
        s = s[:i] + s[i + 1] + s[i] + s[i + 2:]
    if rng.random() < 0.3:
        s = s.lower()
    if rng.random() < 0.2:
        s = s.capitalize() + rng.choice(["", " ?", " !", " stp", " s'il te plaît"])
    return s


def corpus(seed: int = 0, per_template: int = 14) -> list[tuple[str, str, str]]:
    rng = random.Random(seed)
    data = []
    for (intent, dom), templates in T.items():
        doms = (list(PROBLEM_NAMES) if dom == "*P" else list(G) if dom == "*G" else [dom])
        for tpl in templates:
            for _ in range(per_template):
                d = rng.choice(doms)
                c1, c2 = rng.sample(CITIES, 2)
                nums = [rng.randint(1, 13) for _ in range(5)]
                a, a2 = rng.sample(AG, 2)
                s = tpl.format(c1=c1, c2=c2, s=rng.choice(STRATS), lv=rng.choice(["facile", "moyen", "difficile", "complexe", ""]),
                               n1=nums[0], n2=nums[1], n3=nums[2], n4=nums[3], n5=nums[4], t=rng.choice([24, 100, 532, 37]),
                               e=rng.choice(["5x - 7 = 2x + 8", "3x+2=11", "2x = 3x - 4", "x/2 + 1 = 5", "7 = 2x - 3"]),
                               k=rng.randint(3, 8), p=rng.choice(PROBLEM_NAMES.get(d, ["ce problème"])),
                               h=rng.choice(HEURS.get(d, ["manhattan"])), g=rng.choice(G.get(d, ["morpion"])),
                               a=a, a2=a2, d=rng.choice(["facile", "moyen", "difficile"]), f=rng.choice(FILES),
                               col=rng.choice(COLS))
                data.append((_noise(s, rng), intent, d if dom in ("*P", "*G") else dom))
    rng.shuffle(data)
    return data


# ---------------------------------------------------------------------- #
# Modèle
# ---------------------------------------------------------------------- #
class IntentMLP:
    def __init__(self, seed: int = 0):
        rs = np.random.default_rng(seed)
        self.W1 = (rs.standard_normal((DIM, HIDDEN)) * np.sqrt(2 / DIM)).astype(np.float32)
        self.b1 = np.zeros(HIDDEN, np.float32)
        self.Wi = (rs.standard_normal((HIDDEN, len(INTENTS))) * np.sqrt(1 / HIDDEN)).astype(np.float32)
        self.bi = np.zeros(len(INTENTS), np.float32)
        self.Wd = (rs.standard_normal((HIDDEN, len(DOMAINS))) * np.sqrt(1 / HIDDEN)).astype(np.float32)
        self.bd = np.zeros(len(DOMAINS), np.float32)
        self.info: dict = {}

    @staticmethod
    def _softmax(z):
        z = z - z.max(axis=-1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=-1, keepdims=True)

    def forward(self, X, train=False, rs=None):
        H = np.maximum(0, X @ self.W1 + self.b1)
        mask = None
        if train:
            mask = (rs.random(H.shape) > 0.2).astype(np.float32) / 0.8
            H = H * mask
        return H, mask, self._softmax(H @ self.Wi + self.bi), self._softmax(H @ self.Wd + self.bd)

    def fit(self, data, epochs=25, lr=2e-3, batch=64, seed=0):
        rs = np.random.default_rng(seed)
        X = np.stack([features(s) for s, _, _ in data])
        yi = np.array([INTENTS.index(i) for _, i, _ in data])
        yd = np.array([DOMAINS.index(d) for _, _, d in data])
        params = ["W1", "b1", "Wi", "bi", "Wd", "bd"]
        m = {p: np.zeros_like(getattr(self, p)) for p in params}
        v = {p: np.zeros_like(getattr(self, p)) for p in params}
        step, losses = 0, []
        for ep in range(epochs):
            order = rs.permutation(len(X))
            tot = 0.0
            for k in range(0, len(X), batch):
                idx = order[k:k + batch]
                xb, ib, db = X[idx], yi[idx], yd[idx]
                H, mask, Pi, Pd = self.forward(xb, True, rs)
                n = len(idx)
                tot += float(-np.log(Pi[np.arange(n), ib] + 1e-9).sum() - 0.5 * np.log(Pd[np.arange(n), db] + 1e-9).sum())
                gi = Pi.copy(); gi[np.arange(n), ib] -= 1; gi /= n
                gd = Pd.copy(); gd[np.arange(n), db] -= 1; gd *= 0.5 / n
                grads = {"Wi": H.T @ gi, "bi": gi.sum(0), "Wd": H.T @ gd, "bd": gd.sum(0)}
                gH = (gi @ self.Wi.T + gd @ self.Wd.T) * mask * (H > 0)
                grads["W1"] = xb.T @ gH + 1e-5 * self.W1
                grads["b1"] = gH.sum(0)
                step += 1
                for p in params:
                    m[p] = 0.9 * m[p] + 0.1 * grads[p]
                    v[p] = 0.999 * v[p] + 0.001 * grads[p] ** 2
                    mh, vh = m[p] / (1 - 0.9 ** step), v[p] / (1 - 0.999 ** step)
                    setattr(self, p, (getattr(self, p) - lr * mh / (np.sqrt(vh) + 1e-8)).astype(np.float32))
            losses.append(round(tot / len(X), 4))
        return losses

    def predict(self, text: str) -> tuple[dict, dict]:
        _, _, Pi, Pd = self.forward(features(text)[None, :])
        return ({INTENTS[i]: float(p) for i, p in enumerate(Pi[0])},
                {DOMAINS[i]: float(p) for i, p in enumerate(Pd[0])})

    def accuracy(self, data) -> dict:
        ok_i = ok_d = 0
        for s, i, d in data:
            pi, pd = self.predict(s)
            ok_i += max(pi, key=pi.get) == i
            ok_d += max(pd, key=pd.get) == d
        return {"intention": round(ok_i / len(data), 4), "domaine": round(ok_d / len(data), 4)}

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, W1=self.W1, b1=self.b1, Wi=self.Wi, bi=self.bi, Wd=self.Wd, bd=self.bd,
                            version=np.array([VERSION]), info=np.array([repr(self.info)]))

    @classmethod
    def load(cls, path: Path) -> "IntentMLP":
        z = np.load(path, allow_pickle=False)
        if int(z["version"][0]) != VERSION:
            raise ValueError("version")
        m = cls.__new__(cls)
        for p in ("W1", "b1", "Wi", "bi", "Wd", "bd"):
            setattr(m, p, z[p])
        import ast
        m.info = ast.literal_eval(str(z["info"][0]))
        return m


def train(save: bool = True, epochs: int = 12, per_template: int = 14) -> IntentMLP:
    t0 = time.perf_counter()
    data = corpus(seed=0, per_template=per_template)
    split = int(0.85 * len(data))
    model = IntentMLP()
    losses = model.fit(data[:split], epochs=epochs)
    model.info = {"exemples": len(data), "entrainement": split, "validation": len(data) - split,
                  "precision_validation": model.accuracy(data[split:]), "pertes": losses,
                  "parametres": int(DIM * HIDDEN + HIDDEN + HIDDEN * (len(INTENTS) + len(DOMAINS))),
                  "temps_s": round(time.perf_counter() - t0, 2)}
    if save:
        try:
            model.save(MODEL_PATH)
        except OSError:
            pass
    return model


_MODEL: IntentMLP | None = None


def model() -> IntentMLP | None:
    global _MODEL
    if not available():
        return None
    if _MODEL is None:
        try:
            _MODEL = IntentMLP.load(MODEL_PATH)
        except (OSError, ValueError, KeyError):
            _MODEL = train()
    return _MODEL
