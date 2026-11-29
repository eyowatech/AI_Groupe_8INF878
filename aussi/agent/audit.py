"""Observabilité : journal d'audit et métriques (exigences « entreprise »).

Chaque requête produit UNE ligne JSON (JSONL, un fichier par jour) :
horodatage, identifiant de trace, utilisateur, session, message (tronqué),
intention, outil, arguments validés, source de la décision (règles, MLP,
fusion, LLM, contexte), confiance, statut, latence par étape. On peut donc
rejouer et expliquer après coup n'importe quelle décision de l'agent.

Les métriques (débit, latence p50/p95, taux d'erreur, de clarification et de
récupération, répartition par outil et par source) sont calculées sur une
fenêtre glissante en mémoire et exposées par GET /api/agent/metrics.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import Counter, deque

from .memory import HOME

AUDIT_DIR = HOME / "audit"
_LOCK = threading.Lock()
_WINDOW: deque = deque(maxlen=2000)
_STARTED = time.time()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:12]


def log(record: dict):
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}
    with _LOCK:
        _WINDOW.append(record)
        try:
            AUDIT_DIR.mkdir(parents=True, exist_ok=True)
            with open(AUDIT_DIR / f"audit-{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass


def _pct(values, p):
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(p / 100 * len(v)))], 1)


def metrics() -> dict:
    with _LOCK:
        rows = list(_WINDOW)
    lat = [r.get("latence_ms", 0) for r in rows]
    status = Counter(r.get("statut") for r in rows)
    n = len(rows) or 1
    return {
        "requetes": len(rows),
        "disponibilite_s": round(time.time() - _STARTED),
        "latence_ms": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "max": max(lat) if lat else None},
        "statuts": dict(status),
        "taux_succes": round(status.get("ok", 0) / n, 3),
        "taux_clarification": round(status.get("clarification", 0) / n, 3),
        "taux_erreur": round(status.get("erreur", 0) / n, 3),
        "taux_recuperation": round(sum(1 for r in rows if r.get("recuperation")) / n, 3),
        "par_outil": dict(Counter(r.get("outil") for r in rows if r.get("outil")).most_common()),
        "par_source": dict(Counter(r.get("source") for r in rows if r.get("source")).most_common()),
        "dernieres": [{k: r.get(k) for k in ("ts", "trace_id", "message", "outil", "source", "confiance", "statut", "latence_ms")}
                      for r in rows[-15:]][::-1],
    }
