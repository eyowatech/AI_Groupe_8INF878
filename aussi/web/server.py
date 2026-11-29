"""Serveur web local d'AUSSI (bibliothèque standard uniquement).

    GET  /                    assistant conversationnel (projet final)
    GET  /aide                page d'aide de l'assistant
    GET  /classique           interface TP1/TP2 (formulaires)
    GET  /api/health          état du service
    GET  /api/catalog         problèmes, préréglages, heuristiques, stratégies, modes
    GET  /api/tools           définitions d'outils (recherche) pour un LLM
    POST /api/solve | /api/compare | /api/check | /api/game/state | /api/game/decide

  Agent (projet final) :
    POST /api/agent/chat      {message, session?, user?} -> réponse + cartes + trace
    POST /api/agent/reset     {session}
    POST /api/agent/upload    {name, data (base64)} -> classeur déposé dans le bac à sable
    GET  /api/agent/status    composantes (MLP, LLM, RAG, Excel), outils, fichiers
    GET  /api/agent/metrics   observabilité (latences, statuts, outils, sources)
    GET  /api/agent/memory?user=...
    GET  /api/agent/tools     schémas de tous les outils de l'orchestrateur
    GET  /fichiers/<nom>      téléchargement d'un classeur produit par AUSSI

Garde-fous : écoute sur 127.0.0.1 par défaut, taille des requêtes limitée,
téléchargements confinés au bac à sable, erreurs jamais propagées brutes.
"""

from __future__ import annotations

import base64
import json
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import api, game_api

HERE = Path(__file__).parent
CLASSIC = HERE / "index.html"
ASSISTANT = HERE / "assistant.html"
HELP = HERE / "aide.html"
MAX_BODY = 8 * 1024 * 1024
POST_ROUTES = {
    "/api/solve": api.solve,
    "/api/compare": api.compare,
    "/api/check": api.check,
    "/api/game/state": game_api.state,
    "/api/game/decide": game_api.decide,
}


def _agent():
    from ..agent import orchestrator
    return orchestrator.default()


def agent_chat(req):
    msg = req.get("message")
    if not isinstance(msg, str):
        raise ValueError("message manquant")
    return _agent().handle(msg, str(req.get("session") or "web"), str(req.get("user") or "defaut"))


def agent_reset(req):
    _agent().reset(str(req.get("session") or "web"))
    return {"ok": True}


def agent_upload(req):
    from ..agent import excel_tools
    name = Path(str(req.get("name", ""))).name
    if not name.lower().endswith(".xlsx"):
        raise ValueError("Seuls les fichiers .xlsx sont acceptés.")
    data = base64.b64decode(req.get("data", ""), validate=True)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("Fichier trop volumineux (5 Mo maximum).")
    if not data.startswith(b"PK"):
        raise ValueError("Ce n'est pas un classeur Excel valide.")
    excel_tools.SANDBOX.mkdir(parents=True, exist_ok=True)
    (excel_tools.SANDBOX / name).write_bytes(data)
    return {"fichier": name, "octets": len(data), "fichiers": excel_tools.list_files()}


def agent_status():
    from ..agent import excel_tools, nlu_neural, rag
    from ..agent.tools import TOOLS
    o = _agent()
    m = nlu_neural.model()
    return {
        "version": "AUSSI 4.0 — projet final",
        "neuronal": {"disponible": m is not None, **({k: v for k, v in m.info.items() if k != "pertes"} if m else {})},
        "llm": o.llm.status() if o.llm else None,
        "rag": {"passages": len(rag.knowledge_base().passages)},
        "excel": {"disponible": excel_tools.available(), "fichiers": excel_tools.list_files()},
        "outils": {name: {"module": t.module, "label": t.label, "effet": t.effect, "exemples": t.examples}
                   for name, t in TOOLS.items()},
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AUSSI/4.0"

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        try:
            if path in ("/", "/index.html", "/assistant"):
                self._send(200, ASSISTANT.read_bytes(), "text/html; charset=utf-8")
            elif path in ("/aide", "/aide.html"):
                self._send(200, HELP.read_bytes(), "text/html; charset=utf-8")
            elif path == "/classique":
                self._send(200, CLASSIC.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/health":
                self._json(200, {"statut": "ok", "heure": time.strftime("%Y-%m-%dT%H:%M:%S")})
            elif path == "/api/catalog":
                self._json(200, api.catalog())
            elif path == "/api/tools":
                self._json(200, api.tool_definitions())
            elif path == "/api/agent/status":
                self._json(200, agent_status())
            elif path == "/api/agent/metrics":
                from ..agent import audit
                self._json(200, audit.metrics())
            elif path == "/api/agent/tools":
                from ..agent.tools import tool_definitions
                self._json(200, tool_definitions())
            elif path == "/api/agent/memory":
                from ..agent.memory import UserMemory
                user = parse_qs(url.query).get("user", ["defaut"])[0]
                self._json(200, UserMemory(user).snapshot())
            elif path.startswith("/fichiers/"):
                from ..agent import excel_tools
                name = Path(unquote(path[len("/fichiers/"):])).name
                f = (excel_tools.SANDBOX / name).resolve()
                if excel_tools.SANDBOX.resolve() not in f.parents or not f.exists():
                    return self._json(404, {"error": "fichier introuvable"})
                self._send(200, f.read_bytes(),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           {"Content-Disposition": f'attachment; filename="{name}"'})
            else:
                self._json(404, {"error": "introuvable"})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        routes = {**POST_ROUTES, "/api/agent/chat": agent_chat, "/api/agent/reset": agent_reset,
                  "/api/agent/upload": agent_upload}
        route = routes.get(urlparse(self.path).path)
        if route is None:
            return self._json(404, {"error": "introuvable"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_BODY:
                return self._json(413, {"error": "requête trop volumineuse"})
            req = json.loads(self.rfile.read(length) or b"{}")
            self._json(200, route(req))
        except (ValueError, KeyError) as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 — on renvoie l'erreur au client
            traceback.print_exc()
            self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def log_message(self, fmt, *args):
        print(f"[AUSSI] {self.address_string()} {fmt % args}")


def serve(host: str = "127.0.0.1", port: int = 8000, open_browser: bool = True):
    server = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"AUSSI écoute sur {url}  (Ctrl+C pour arrêter)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAUSSI se met en veille.")
    finally:
        server.server_close()
