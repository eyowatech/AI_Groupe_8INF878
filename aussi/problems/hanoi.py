"""Tours de Hanoï généralisées (projet final : nouveau problème de recherche).

n disques, p tiges (p ≥ 3). État : tuple de p tuples, chaque tuple liste les
disques d'une tige du bas vers le haut (1 = le plus petit). Action : (i, j) =
déplacer le disque du sommet de la tige i vers la tige j, si ce disque est plus
petit que celui du sommet de j.

But : tous les disques sur la dernière tige. Le nombre de coups optimal est
connu (2^n − 1 avec 3 tiges) : il sert d'oracle dans les tests.

Heuristiques (vérifiées empiriquement par `python -m aussi check hanoi`) :
  * hors_cible ✔ (admissible et consistante) : disques hors de la tige cible ;
    chacun doit bouger au moins une fois et un coup ne déplace qu'un disque ;
  * plus_grand_mal_place ≈ (admissible, NON consistante) : soit k le plus grand
    disque mal placé ; quand k rejoint la cible, les k − 1 plus petits sont tous
    sur la 3e tige et il faut encore ≥ 2^(k−1) − 1 coups pour les empiler :
    h = max(hors_cible, 2^(k−1)). Après le coup de k, h chute de 2^(k−1) à
    2^(k−2) : exemple réel d'heuristique admissible mais incohérente, que la
    réouverture d'états du Graph-Search d'AUSSI gère sans perdre l'optimalité ;
  * distance_exacte ✔ (3 tiges) : h = h* calculée récursivement
    (f(k, t) = f(k−1, t) si k est déjà sur t, sinon f(k−1, autre) + 2^(k−1)).
    A* ne développe alors que les nœuds du chemin optimal : borne idéale ;
  * zero.
"""

from __future__ import annotations

from ..core.problem import Problem


class Hanoi(Problem):
    name = "hanoi"
    heuristics = {
        "hors_cible": "nombre de disques hors de la tige cible ✔ admissible et consistante",
        "plus_grand_mal_place": "max(hors cible, 2^(k−1)), k = plus grand disque mal placé — admissible, NON consistante",
        "distance_exacte": "h = h* calculée récursivement (3 tiges ; sinon hors_cible) ✔",
        "zero": "h(n) = 0 (aucune information)",
    }
    default_heuristic = "hors_cible"

    def __init__(self, disks: int = 4, pegs: int = 3, heuristic=None, start=None):
        if not 1 <= disks <= 12:
            raise ValueError("Le nombre de disques doit être entre 1 et 12.")
        if not 3 <= pegs <= 5:
            raise ValueError("Le nombre de tiges doit être entre 3 et 5.")
        self.n, self.p = int(disks), int(pegs)
        self._start = start or (tuple(range(self.n, 0, -1)),) + ((),) * (self.p - 1)
        super().__init__(heuristic)

    @property
    def initial_state(self):
        return self._start

    def is_goal(self, state):
        return len(state[-1]) == self.n

    def actions(self, state):
        out = []
        for i, src in enumerate(state):
            if not src:
                continue
            d = src[-1]
            for j, dst in enumerate(state):
                if i != j and (not dst or dst[-1] > d):
                    out.append((i, j))
        return out

    def result(self, state, action):
        i, j = action
        pegs = list(state)
        d = pegs[i][-1]
        pegs[i] = pegs[i][:-1]
        pegs[j] = pegs[j] + (d,)
        return tuple(pegs)

    # ------------------------------------------------------------------ #
    def h_hors_cible(self, s):
        return self.n - len([d for d in s[-1]])

    def h_plus_grand_mal_place(self, s):
        # le préfixe bien placé de la tige cible : disques n, n-1, ... posés dans l'ordre
        target = s[-1]
        ok = 0
        for idx, d in enumerate(target):
            if d == self.n - idx:
                ok += 1
            else:
                break
        k = self.n - ok          # plus grand disque mal placé
        if k == 0:
            return 0
        off = self.n - ok
        return max(off, 2 ** (k - 1)) if self.p == 3 else off

    def h_distance_exacte(self, s):
        if self.p != 3:
            return self.h_hors_cible(s)
        pos = {}
        for i, peg in enumerate(s):
            for d in peg:
                pos[d] = i
        total, target = 0, 2
        for k in range(self.n, 0, -1):
            if pos[k] != target:
                target = 3 - pos[k] - target
                total += 2 ** (k - 1)
        return total

    # ------------------------------------------------------------------ #
    def describe_action(self, state, action, next_state):
        i, j = action
        return f"disque {state[i][-1]} : tige {chr(65 + i)} → tige {chr(65 + j)}"

    def render(self, state):
        return "  ".join(f"{chr(65 + i)}[{' '.join(map(str, peg))}]" for i, peg in enumerate(state))

    def to_view(self, state):
        return [list(peg) for peg in state]

    def view_meta(self):
        return {"type": "hanoi", "disks": self.n, "pegs": self.p}

    def summary(self):
        return f"Tours de Hanoï ({self.n} disques, {self.p} tiges)"


PRESETS = {
    "3_disques": {"disks": 3, "pegs": 3},
    "5_disques": {"disks": 5, "pegs": 3},
    "7_disques": {"disks": 7, "pegs": 3},
    "4_tiges": {"disks": 6, "pegs": 4},
}


def from_params(p: dict) -> Hanoi:
    preset = p.get("preset")
    cfg = dict(PRESETS.get(preset, {})) if preset else {}
    if preset and preset not in PRESETS:
        raise ValueError(f"Préréglage inconnu '{preset}'. Choix : {', '.join(PRESETS)}")
    for key in ("disks", "pegs"):
        if p.get(key) not in (None, ""):
            cfg[key] = int(p[key])
    cfg.setdefault("disks", 4)
    return Hanoi(heuristic=p.get("heuristic"), **cfg)
