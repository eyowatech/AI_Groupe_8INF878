"""Grand modèle de langage OPTIONNEL (composante neuronale « lourde »).

AUSSI fonctionne entièrement sans LLM. S'il est configuré, le LLM n'est
consulté que dans deux cas, et toujours sous contrôle symbolique :
  1. arbitrage : quand le MLP et les règles sont peu confiants ou en
     désaccord, le LLM CHOISIT parmi une liste fermée d'intentions candidates
     (sortie contrainte, validée ensuite) — il ne peut pas inventer d'outil ;
  2. RAG génératif : reformuler une réponse à partir des seuls passages
     retrouvés, avec citations.

Fournisseurs (bibliothèque standard uniquement, via HTTP) :
  * Anthropic (Claude) si ANTHROPIC_API_KEY est défini ;
  * Ollama (modèle local, ex. qwen2.5:3b) si AUSSI_LLM=ollama.
Sélection : AUSSI_LLM = auto (défaut) | anthropic | ollama | aucun.
Toute erreur réseau ou délai dépassé -> None : l'orchestrateur continue sans LLM.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request


class LLM:
    name = "llm"

    def __init__(self, model: str, timeout: float):
        self.model, self.timeout = model, timeout
        self.calls, self.failures, self.total_s = 0, 0, 0.0

    def _post(self, url, payload, headers):
        req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json", **headers})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def complete(self, system: str, user: str, max_tokens: int = 300) -> str | None:
        t0 = time.perf_counter()
        self.calls += 1
        try:
            return self._complete(system, user, max_tokens)
        except Exception:  # noqa: BLE001 — le LLM est optionnel : on dégrade proprement
            self.failures += 1
            return None
        finally:
            self.total_s += time.perf_counter() - t0

    def choose(self, message: str, options: dict[str, str]) -> str | None:
        """Choix CONTRAINT parmi des options fermées (nom -> description)."""
        menu = "\n".join(f"- {k} : {v}" for k, v in options.items())
        out = self.complete("Tu es le routeur d'un assistant. Réponds par UN SEUL identifiant de la liste, sans autre texte.",
                            f"Demande : « {message} »\nIdentifiants possibles :\n{menu}\nIdentifiant :", max_tokens=12)
        if not out:
            return None
        for k in sorted(options, key=len, reverse=True):
            if re.search(rf"\b{re.escape(k)}\b", out):
                return k
        return None

    def status(self) -> dict:
        return {"fournisseur": self.name, "modele": self.model, "appels": self.calls, "echecs": self.failures,
                "latence_moyenne_s": round(self.total_s / self.calls, 2) if self.calls else None}


class Anthropic(LLM):
    name = "anthropic"

    def _complete(self, system, user, max_tokens):
        base = os.environ.get("AUSSI_ANTHROPIC_URL", "https://api.anthropic.com")
        r = self._post(f"{base}/v1/messages",
                       {"model": self.model, "max_tokens": max_tokens, "system": system,
                        "messages": [{"role": "user", "content": user}]},
                       {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in r.get("content", []))


class Ollama(LLM):
    name = "ollama"

    def _complete(self, system, user, max_tokens):
        host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        r = self._post(f"{host}/api/chat",
                       {"model": self.model, "stream": False, "options": {"temperature": 0, "num_predict": max_tokens},
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, {})
        return r.get("message", {}).get("content", "")


def from_env() -> LLM | None:
    mode = os.environ.get("AUSSI_LLM", "auto").lower()
    if mode in ("aucun", "none", "off", "0"):
        return None
    if mode in ("anthropic", "auto") and os.environ.get("ANTHROPIC_API_KEY"):
        return Anthropic(os.environ.get("AUSSI_LLM_MODEL", "claude-haiku-5-5"), timeout=20)
    if mode == "ollama":
        return Ollama(os.environ.get("AUSSI_LLM_MODEL", "qwen2.5:3b-instruct-q4_K_M"), timeout=90)
    return None
