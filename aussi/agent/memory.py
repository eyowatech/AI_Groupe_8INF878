"""Mémoire utilisateur persistante (piste 4 du projet).

Une mémoire par utilisateur (isolation des données), au format JSON lisible,
écrite de façon atomique (fichier temporaire + rename) et protégée par un
verrou : plusieurs onglets / requêtes simultanées ne la corrompent pas.

Trois niveaux, comme dans les architectures agentiques usuelles :
  * profil et préférences (sémantique) : nom, stratégie, mode, agent, ville...
    -> servent de valeurs par défaut à l'orchestrateur ;
  * faits libres (« retiens que ... ») -> consultables et indexés par le RAG ;
  * épisodique : historique des requêtes et statistiques (outils, parties).

La mémoire de travail de la conversation (dernier résultat, partie en cours,
question en attente) vit dans la session de l'orchestrateur, pas ici.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

HOME = Path(os.environ.get("AUSSI_HOME", Path.home() / ".aussi"))

#: préférences reconnues : clé -> description (sert aussi à l'aide)
PREFERENCES = {
    "strategie": "stratégie de recherche par défaut (bfs, ucs, greedy, astar...)",
    "mode": "graph ou tree",
    "agent": "adversaire par défaut dans les jeux (minimax, mcts, qlearning, aleatoire)",
    "temps": "temps de réflexion par coup (s)",
    "ville": "ville de départ habituelle (navigation)",
    "jeu": "jeu préféré",
    "niveau": "difficulté préférée (facile, moyen, difficile)",
}

_LOCK = threading.Lock()


def _empty() -> dict:
    return {"profil": {}, "preferences": {}, "faits": [],
            "statistiques": {"requetes": 0, "outils": {}, "parties": {"gagnees": 0, "perdues": 0, "nulles": 0}},
            "historique": []}


class UserMemory:
    def __init__(self, user: str = "defaut", root: Path | None = None):
        safe = re.sub(r"[^a-zA-Z0-9_-]", "_", user)[:40] or "defaut"
        self.user = safe
        self.path = (root or HOME / "memoire") / f"{safe}.json"
        self.data = self._load()

    # ------------------------------------------------------------------ #
    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            base = _empty()
            base.update(data)
            return base
        except (OSError, ValueError):
            return _empty()

    def save(self):
        with _LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    # ------------------------------------------------------------------ #
    @property
    def name(self) -> str | None:
        return self.data["profil"].get("nom")

    def set_name(self, name: str):
        self.data["profil"]["nom"] = name.strip().title()
        self.save()

    def pref(self, key: str, default=None):
        return self.data["preferences"].get(key, default)

    def set_pref(self, key: str, value):
        if key not in PREFERENCES:
            raise ValueError(f"Préférence inconnue '{key}'. Choix : {', '.join(PREFERENCES)}")
        self.data["preferences"][key] = value
        self.save()

    def remember(self, fact: str):
        fact = fact.strip().rstrip(".")
        if fact and fact not in self.data["faits"]:
            self.data["faits"].append(fact)
            self.save()

    def forget(self, what: str = "tout") -> str:
        if what in ("tout", "all", None):
            self.data = _empty()
            self.save()
            return "toute la mémoire"
        if what in self.data["preferences"]:
            del self.data["preferences"][what]
            self.save()
            return f"la préférence « {what} »"
        if what == "faits":
            self.data["faits"] = []
            self.save()
            return "les faits mémorisés"
        raise ValueError(f"Rien à oublier sous le nom « {what} ».")

    # ------------------------------------------------------------------ #
    def record(self, message: str, tool: str | None, status: str):
        st = self.data["statistiques"]
        st["requetes"] += 1
        if tool:
            st["outils"][tool] = st["outils"].get(tool, 0) + 1
        self.data["historique"] = (self.data["historique"] + [
            {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "message": message[:200], "outil": tool, "statut": status}
        ])[-100:]
        self.save()

    def record_game(self, outcome: str):
        key = {"victoire": "gagnees", "defaite": "perdues"}.get(outcome, "nulles")
        self.data["statistiques"]["parties"][key] += 1
        self.save()

    def favourite_tool(self) -> str | None:
        tools = self.data["statistiques"]["outils"]
        return max(tools, key=tools.get) if tools else None

    def snapshot(self) -> dict:
        return {"utilisateur": self.user, **json.loads(json.dumps(self.data))}
