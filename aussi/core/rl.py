"""Apprentissage par renforcement : Q-learning tabulaire en auto-apprentissage.

Comme Minimax et MCTS, ce moteur ne connaît AUCUN jeu : il n'utilise que le
contrat `Game` (actions, result, is_terminal, utility, to_move). Il convient
aux jeux dont l'espace d'états tient en mémoire (Tic-Tac-Toe 3×3 : 5 478
états ; Nim à petits tas).

Récompense (clairement définie) : à la fin d'une partie, utility(s, p) du
point de vue du joueur p qui vient de jouer : +1 victoire, 0 nulle, −1
défaite ; 0 à chaque coup intermédiaire.

Mise à jour « négamax » (jeu à somme nulle, tours alternés) : l'état suivant
appartient à l'adversaire, donc sa meilleure valeur est un coût pour nous :

    Q(s, a) ← Q(s, a) + α · [ r + γ · (−max_a' Q(s', a')) − Q(s, a) ]

Le même tableau Q sert aux deux joueurs (Q est toujours exprimé du point de vue
du joueur au trait), ce qui double la quantité d'expérience par partie.
Exploration ε-glouton avec ε décroissant linéairement.
"""

from __future__ import annotations

import pickle
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .game import Game


@dataclass
class TrainingReport:
    episodes: int
    time_s: float
    states: int
    entries: int
    curve: list[dict] = field(default_factory=list)   # [{episode, victoires, nulles, defaites}] contre l'aléatoire

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class QLearner:
    def __init__(self, alpha: float = 0.3, gamma: float = 1.0, epsilon: float = 1.0,
                 epsilon_min: float = 0.05, seed: int | None = 0):
        self.alpha, self.gamma = alpha, gamma
        self.epsilon, self.epsilon_min = epsilon, epsilon_min
        self.rng = random.Random(seed)
        self.q: dict[Any, dict[Any, float]] = {}
        self.episodes = 0

    # ------------------------------------------------------------------ #
    def values(self, game: Game, state) -> dict[Any, float]:
        row = self.q.get(state)
        if row is None:
            row = {a: 0.0 for a in game.actions(state)}
            self.q[state] = row
        return row

    def best_action(self, game: Game, state):
        row = self.values(game, state)
        best = max(row.values())
        # départage aléatoire mais reproductible : l'ordre de `actions` est conservé
        return next(a for a, v in row.items() if v == best)

    def _next_value(self, game: Game, state) -> float:
        if game.is_terminal(state):
            return 0.0
        return max(self.values(game, state).values())

    # ------------------------------------------------------------------ #
    def train(self, game: Game, episodes: int = 50_000, eval_every: int = 0, eval_games: int = 200,
              on_progress: Callable[[int, dict], None] | None = None) -> TrainingReport:
        t0 = time.perf_counter()
        eps0 = self.epsilon
        curve = []
        if eval_every:
            curve.append({"episode": self.episodes, **self.evaluate(game, eval_games)})
        for ep in range(episodes):
            eps = max(self.epsilon_min, eps0 * (1 - ep / max(1, episodes)))
            s = game.initial_state()
            while not game.is_terminal(s):
                row = self.values(game, s)
                a = (self.rng.choice(list(row)) if self.rng.random() < eps
                     else self.best_action(game, s))
                player = game.to_move(s)
                s2 = game.result(s, a)
                if game.is_terminal(s2):
                    target = game.utility(s2, player)
                else:
                    target = -self.gamma * self._next_value(game, s2)
                row[a] += self.alpha * (target - row[a])
                s = s2
            self.episodes += 1
            if eval_every and (ep + 1) % eval_every == 0:
                point = {"episode": self.episodes, **self.evaluate(game, eval_games)}
                curve.append(point)
                if on_progress:
                    on_progress(ep + 1, point)
        entries = sum(len(r) for r in self.q.values())
        return TrainingReport(episodes, time.perf_counter() - t0, len(self.q), entries, curve)

    def evaluate(self, game: Game, n: int = 200, seed: int = 123) -> dict:
        """Joue n parties contre un agent aléatoire (moitié en premier, moitié en second)."""
        rng = random.Random(seed)
        out = {"victoires": 0, "nulles": 0, "defaites": 0}
        first, _ = game.players()
        for i in range(n):
            me = first if i % 2 == 0 else game.opponent(first)
            s = game.initial_state()
            while not game.is_terminal(s):
                if game.to_move(s) == me:
                    a = self.best_action(game, s)
                else:
                    a = rng.choice(list(game.actions(s)))
                s = game.result(s, a)
            u = game.utility(s, me)
            out["victoires" if u > 0 else "defaites" if u < 0 else "nulles"] += 1
        return out

    # ------------------------------------------------------------------ #
    def save(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump({"q": self.q, "episodes": self.episodes}, f)

    @classmethod
    def load(cls, path: str | Path) -> "QLearner":
        with open(path, "rb") as f:
            data = pickle.load(f)
        learner = cls()
        learner.q, learner.episodes = data["q"], data["episodes"]
        return learner


# ---------------------------------------------------------------------- #
# Cache des politiques apprises (une par jeu et par paramètres)
# ---------------------------------------------------------------------- #
_LEARNERS: dict[str, QLearner] = {}
MODEL_DIR = Path.home() / ".aussi" / "rl"


def learner_for(game: Game, episodes: int = 50_000, retrain: bool = False) -> tuple[QLearner, TrainingReport | None]:
    """Politique Q apprise pour `game` : en mémoire, sinon sur disque, sinon entraînée."""
    key = game.summary()
    path = MODEL_DIR / (("".join(c if c.isalnum() else "_" for c in key)) + ".pkl")
    if not retrain and key in _LEARNERS and _LEARNERS[key].episodes >= episodes:
        return _LEARNERS[key], None
    if not retrain and path.exists():
        try:
            learner = QLearner.load(path)
            if learner.episodes >= episodes:
                _LEARNERS[key] = learner
                return learner, None
        except Exception:  # noqa: BLE001 — fichier corrompu : on réentraîne
            pass
    learner = QLearner()
    report = learner.train(game, episodes, eval_every=max(1, episodes // 10))
    _LEARNERS[key] = learner
    try:
        learner.save(path)
    except OSError:
        pass
    return learner, report
