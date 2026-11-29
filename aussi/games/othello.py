"""Othello / Reversi (projet final : nouveau jeu pour Minimax alpha-bêta et MCTS).

Grille n×n (n pair, 6 par défaut pour rester jouable en Python pur, 8 possible).
Un coup pose un pion qui doit encadrer au moins une ligne de pions adverses,
qui sont alors retournés. Sans coup légal, le joueur PASSE (action « passe ») ;
la partie s'arrête quand aucun des deux ne peut jouer. Gagne celui qui a le
plus de pions.

C'est le premier jeu d'AUSSI où le nombre de coups légaux varie fortement et
où un coup modifie plusieurs cases : il valide la généralité du contrat `Game`
sans toucher aux moteurs.

Évaluations (du point de vue de `player`, dans [-1, 1]) :
  * positionnelle : table de poids (coins +, cases X/C −) + mobilité ;
  * pions : différence de pions (évaluation naïve, pour comparaison).
"""

from __future__ import annotations

import math
from typing import NamedTuple

from ..core.game import Game

EMPTY, BLACK, WHITE = ".", "N", "B"
DIRS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
PASS = -1


class OthelloState(NamedTuple):
    cells: tuple[str, ...]
    player: str
    passes: int          # passes consécutives (2 = fin)


class Othello(Game):
    name = "othello"
    label = "Othello"
    evaluations = {
        "neutre": "0 pour tout état non terminal",
        "positionnelle": "poids des cases (coins +, cases adjacentes aux coins −) + mobilité",
        "pions": "différence de pions (naïve : favorise les retournements immédiats)",
    }
    default_evaluation = "positionnelle"

    def __init__(self, size: int = 6):
        size = int(size)
        if size not in (4, 6, 8):
            raise ValueError("Taille d'Othello : 4, 6 ou 8.")
        self.n = size
        self.weights = self._weights()
        # ordre d'exploration : coins d'abord, cases X en dernier (meilleur élagage)
        self.order = sorted(range(size * size), key=lambda i: -self.weights[i])

    def _weights(self):
        n = self.n
        w = [1] * (n * n)
        corners = {(0, 0), (0, n - 1), (n - 1, 0), (n - 1, n - 1)}
        for r in range(n):
            for c in range(n):
                i = r * n + c
                if (r, c) in corners:
                    w[i] = 20
                elif any(abs(r - cr) <= 1 and abs(c - cc) <= 1 for cr, cc in corners):
                    w[i] = -7 if (r in (0, n - 1) or c in (0, n - 1)) else -10
                elif r in (0, n - 1) or c in (0, n - 1):
                    w[i] = 4
        return w

    # ------------------------------------------------------------------ #
    def initial_state(self):
        n, m = self.n, self.n // 2
        cells = [EMPTY] * (n * n)
        cells[(m - 1) * n + m - 1] = cells[m * n + m] = WHITE
        cells[(m - 1) * n + m] = cells[m * n + m - 1] = BLACK
        return OthelloState(tuple(cells), BLACK, 0)

    def players(self):
        return (BLACK, WHITE)

    def to_move(self, state):
        return state.player

    def _flips(self, cells, i, player):
        n = self.n
        other = WHITE if player == BLACK else BLACK
        r0, c0 = divmod(i, n)
        out = []
        for dr, dc in DIRS:
            r, c, line = r0 + dr, c0 + dc, []
            while 0 <= r < n and 0 <= c < n and cells[r * n + c] == other:
                line.append(r * n + c)
                r += dr
                c += dc
            if line and 0 <= r < n and 0 <= c < n and cells[r * n + c] == player:
                out.extend(line)
        return out

    def _moves(self, cells, player):
        return [i for i in self.order if cells[i] == EMPTY and self._flips(cells, i, player)]

    def actions(self, state):
        if self.is_terminal(state):
            return []
        moves = self._moves(state.cells, state.player)
        return moves or [PASS]

    def result(self, state, action):
        other = WHITE if state.player == BLACK else BLACK
        if action == PASS:
            return OthelloState(state.cells, other, state.passes + 1)
        flips = self._flips(state.cells, action, state.player)
        if not flips:
            raise ValueError("coup illégal")
        cells = list(state.cells)
        cells[action] = state.player
        for j in flips:
            cells[j] = state.player
        return OthelloState(tuple(cells), other, 0)

    def is_terminal(self, state):
        if state.passes >= 2 or EMPTY not in state.cells:
            return True
        return False

    def utility(self, state, player):
        mine = state.cells.count(player)
        theirs = state.cells.count(WHITE if player == BLACK else BLACK)
        return (mine > theirs) - (mine < theirs)

    # ------------------------------------------------------------------ #
    def e_pions(self, state, player):
        other = WHITE if player == BLACK else BLACK
        return math.tanh((state.cells.count(player) - state.cells.count(other)) / 8)

    def e_positionnelle(self, state, player):
        other = WHITE if player == BLACK else BLACK
        pos = sum(w for w, c in zip(self.weights, state.cells) if c == player) \
            - sum(w for w, c in zip(self.weights, state.cells) if c == other)
        mob = len(self._moves(state.cells, player)) - len(self._moves(state.cells, other))
        return math.tanh((pos + 3 * mob) / 40)

    # ------------------------------------------------------------------ #
    def action_to_str(self, action):
        if action == PASS:
            return "passe"
        r, c = divmod(action, self.n)
        return f"{'abcdefgh'[c]}{r + 1}"

    def player_to_str(self, player):
        return "Noir" if player == BLACK else "Blanc"

    def render(self, state):
        n = self.n
        head = "  " + " ".join("abcdefgh"[:n])
        rows = [f"{r + 1} " + " ".join(state.cells[r * n:(r + 1) * n]) for r in range(n)]
        score = f"Noir {state.cells.count(BLACK)} – Blanc {state.cells.count(WHITE)}"
        return "\n".join([head, *rows, score])

    def summary(self):
        return f"Othello {self.n}×{self.n}"
