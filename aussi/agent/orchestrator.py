"""Orchestrateur d'AUSSI : boucle agentique perception → décision → action → observation.

Pour chaque message :
  0. Garde-fous d'entrée (longueur, contenu vide).
  1. Réponse à une question en attente ? (information manquante, choix
     d'ambiguïté, confirmation d'une action irréversible).
  2. Découpage en étapes (« résous X puis exporte ça ») -> plan séquentiel.
  3. Pour chaque étape :
       a. compréhension neurosymbolique (neurosym.interpret) ;
       b. préparation : paramètres extraits + préférences mémorisées ;
       c. validation symbolique (tools.validate) -> réparation, question ou refus ;
       d. confirmation humaine si l'outil est destructif ;
       e. exécution (limites de temps / mémoire) avec récupération d'erreurs ;
       f. présentation (phrase + carte), mise à jour du contexte et de la mémoire.
  4. Audit : une ligne JSON par requête (décision, source, latences).

Chaque étape alimente une TRACE affichée dans l'interface : l'utilisateur voit
ce que le réseau a proposé, ce que les règles ont vérifié et pourquoi.
"""

from __future__ import annotations

import re
import threading
import time
import traceback
from dataclasses import dataclass, field

from . import audit, llm as llm_mod, neurosym, present
from .memory import UserMemory
from .neurosym import INTENT_LABELS
from .text import fuzzy, has_any, norm
from .tools import TOOLS, Invalid, NeedInfo, validate

MAX_LEN = 1000
SPLIT = re.compile(r"\s*(?:,\s*)?\b(?:puis|ensuite|et ensuite|apres ca|après ça|et apres|et après)\b\s*", re.I)
YES = ["oui", "yes", "ok", "d'accord", "vas-y", "vas y", "confirme", "je confirme", "go", "bien sur", "ouais", "c'est bon"]
NO = ["non", "annule", "stop", "laisse tomber", "pas maintenant", "no"]


@dataclass
class Session:
    id: str
    memory: UserMemory
    llm: object | None = None
    history: list = field(default_factory=list)
    last_call: tuple | None = None          # (outil, arguments validés)
    last_result: tuple | None = None        # (outil, résultat brut)
    game: dict | None = None                # partie en cours
    pending: dict | None = None             # question en attente
    notes: list = field(default_factory=list)
    recovered: bool = False


class Orchestrator:
    def __init__(self, llm=None, use_neural: bool = True, use_rules: bool = True):
        self.llm = llm if llm is not None else llm_mod.from_env()
        self.use_neural, self.use_rules = use_neural, use_rules
        self.sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def session(self, session_id: str = "defaut", user: str = "defaut") -> Session:
        with self._lock:
            s = self.sessions.get(session_id)
            if s is None:
                s = self.sessions[session_id] = Session(session_id, UserMemory(user), self.llm)
            return s

    def reset(self, session_id: str):
        with self._lock:
            self.sessions.pop(session_id, None)

    # ------------------------------------------------------------------ #
    def handle(self, message: str, session_id: str = "defaut", user: str = "defaut") -> dict:
        t0 = time.perf_counter()
        ctx = self.session(session_id, user)
        trace_id = audit.new_trace_id()
        trace: list[dict] = []
        message = (message or "").strip()
        if not message:
            return self._reply(trace_id, "Écris-moi une demande, par exemple « Résous le taquin difficile ».", trace, status="vide")
        if len(message) > MAX_LEN:
            return self._reply(trace_id, f"Message trop long ({len(message)} caractères, maximum {MAX_LEN}).", trace,
                               status="refuse")
        ctx.history.append({"role": "user", "text": message})

        out = None
        if ctx.pending:
            out = self._resume(message, ctx, trace)
        if out is None:
            steps = [s for s in SPLIT.split(message) if s.strip()] if SPLIT.search(message) else [message]
            if len(steps) > 1:
                trace.append(self._step("Planification", f"demande en {len(steps)} étapes : " + " | ".join(steps), 0))
            outs = [self._run_step(s, ctx, trace) for s in steps[:4]]
            out = self._merge(outs)

        out["trace_id"] = trace_id
        out["trace"] = trace
        out["latence_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["contexte"] = {"partie": bool(ctx.game), "dernier_outil": ctx.last_call[0] if ctx.last_call else None,
                           "en_attente": bool(ctx.pending), "utilisateur": ctx.memory.name}
        ctx.history.append({"role": "assistant", "text": out["reply"]})
        tool = out.get("decision", {}).get("outil")
        ctx.memory.record(message, tool, out.get("statut", "ok"))
        audit.log({"trace_id": trace_id, "session": session_id, "utilisateur": ctx.memory.user, "message": message[:200],
                   "intention": out.get("decision", {}).get("intention"), "outil": tool,
                   "arguments": out.get("decision", {}).get("arguments"), "source": out.get("decision", {}).get("source"),
                   "confiance": out.get("decision", {}).get("confiance"), "statut": out.get("statut"),
                   "recuperation": out.get("recuperation", False), "latence_ms": out["latence_ms"],
                   "etapes": [{"etape": t["etape"], "ms": t["ms"]} for t in trace]})
        return out

    # ------------------------------------------------------------------ #
    def _run_step(self, text: str, ctx: Session, trace: list) -> dict:
        ctx.notes, ctx.recovered = [], False
        t = time.perf_counter()
        interp = neurosym.interpret(text, ctx, self.llm, self.use_neural, self.use_rules)
        nn = interp.neural
        detail = (f"« {text} » → {INTENT_LABELS.get(interp.intent, interp.intent)}"
                  f"{' / ' + interp.domain if interp.domain else ''} (confiance {interp.confidence:.2f}, source : {interp.source})")
        trace.append(self._step("Compréhension", detail, t, explain=interp.explain()))
        decision = {"intention": interp.intent, "domaine": interp.domain, "source": interp.source,
                    "confiance": round(interp.confidence, 3), "neuronal": nn, "symbolique": interp.symbolic,
                    "accord": interp.agreement}

        if interp.ambiguous:
            opts = neurosym.options_for(interp)
            if not opts:
                return self._out_of_scope(text, ctx, decision)
            ctx.pending = {"kind": "choice", "text": text, "options": opts}
            q = "Je ne suis pas certain de comprendre. Tu veux :"
            return {"reply": q, "cards": [], "statut": "clarification", "decision": decision,
                    "pending": {"question": q, "options": [INTENT_LABELS[i] for i, _ in opts]},
                    "suggestions": [INTENT_LABELS[i] for i, _ in opts]}
        if interp.intent == "salutation":
            name = ctx.memory.name
            return {"reply": f"Bonjour{' ' + name if name else ''} ! Je suis AUSSI. Demande-moi de résoudre un problème, "
                             "de jouer, d'analyser un fichier Excel ou de t'expliquer une notion du cours.",
                    "cards": [], "statut": "ok", "decision": decision,
                    "suggestions": ["Que sais-tu faire ?", "Trouve le chemin le plus court de Québec à Gaspé"]}
        if interp.intent == "hors_domaine":
            return self._out_of_scope(text, ctx, decision)
        return self._execute(interp.intent, interp.args, ctx, trace, decision)

    def _execute(self, tool_name: str, args: dict, ctx: Session, trace: list, decision: dict, confirmed=False) -> dict:
        tool = TOOLS[tool_name]
        decision["outil"] = tool_name
        # Validation symbolique
        t = time.perf_counter()
        try:
            args = validate(tool_name, args, ctx)
        except NeedInfo as e:
            trace.append(self._step("Validation", f"information manquante : {e.slot}", t))
            ctx.pending = {"kind": "slot", "tool": tool_name, "args": args, "slot": e.slot, "options": e.options,
                           "decision": decision}
            return {"reply": e.question, "cards": [], "statut": "clarification", "decision": decision,
                    "pending": {"question": e.question, "options": e.options}, "suggestions": e.options}
        except Invalid as e:
            trace.append(self._step("Validation", f"refusé : {e}", t))
            if e.slot and e.options:
                ctx.pending = {"kind": "slot", "tool": tool_name, "args": args, "slot": e.slot, "options": e.options,
                               "decision": decision}
            msg = str(e) + (" Choix possibles :" if e.options else "")
            return {"reply": msg, "cards": [], "statut": "clarification" if e.options else "erreur", "decision": decision,
                    "pending": {"question": msg, "options": e.options} if e.options else None, "suggestions": e.options}
        shown = {k: v for k, v in args.items() if not k.startswith("_")}
        trace.append(self._step("Validation", f"{tool_name}({_fmt(shown)}) ✓", t))
        decision["arguments"] = shown
        # Confirmation humaine (actions irréversibles)
        if tool.effect == "destructif" and not confirmed:
            ctx.pending = {"kind": "confirm", "tool": tool_name, "args": args, "decision": decision}
            q = f"Action irréversible : {tool.description} Confirmes-tu ?"
            return {"reply": q, "cards": [], "statut": "confirmation", "decision": decision,
                    "pending": {"question": q, "options": ["Oui", "Non"]}, "suggestions": ["Oui", "Non"]}
        # Exécution
        t = time.perf_counter()
        try:
            res = tool.run(args, ctx)
        except NeedInfo as e:
            ctx.pending = {"kind": "slot", "tool": tool_name, "args": args, "slot": e.slot, "options": e.options,
                           "decision": decision}
            return {"reply": e.question, "cards": [], "statut": "clarification", "decision": decision,
                    "pending": {"question": e.question, "options": e.options}, "suggestions": e.options}
        except Invalid as e:
            trace.append(self._step("Exécution", f"refusé : {e}", t))
            return {"reply": str(e) + (" Coups possibles : " + ", ".join(e.options) if e.slot == "coup" else ""),
                    "cards": self._board_card(ctx), "statut": "erreur", "decision": decision,
                    "suggestions": e.options[:6]}
        except (ValueError, KeyError, FileNotFoundError, RuntimeError) as e:
            trace.append(self._step("Exécution", f"erreur : {e}", t))
            return {"reply": f"Je n'ai pas pu terminer : {e}", "cards": [], "statut": "erreur", "decision": decision,
                    "suggestions": ["Aide"]}
        except Exception as e:  # noqa: BLE001 — jamais de plantage côté utilisateur
            traceback.print_exc()
            trace.append(self._step("Exécution", f"erreur interne : {type(e).__name__}", t))
            return {"reply": f"Erreur interne ({type(e).__name__}). L'incident est journalisé.", "cards": [],
                    "statut": "erreur", "decision": decision}
        trace.append(self._step("Exécution", f"{TOOLS[tool_name].module} · {tool.label}", t))
        # Présentation
        t = time.perf_counter()
        text, card, sugg = present.render(tool_name, res, args, ctx)
        notes = [n for n in ctx.notes if isinstance(n, str)]
        if notes:
            text = " ".join(f"_{n}_" for n in notes) + " " + text
        trace.append(self._step("Présentation", "réponse rédigée par gabarit (chiffres exacts, sans LLM)", t))
        if tool_name not in ("excel_exporter", "aide", "memoire_consulter"):
            ctx.last_result = (tool_name, res)
        if tool_name in ("resoudre", "comparer", "verifier_heuristique"):
            ctx.last_call = (tool_name, {k: v for k, v in args.items() if k != "_explicit_strategy"})
        return {"reply": text, "cards": [card], "statut": "ok", "decision": decision, "suggestions": sugg,
                "recuperation": ctx.recovered}

    # ------------------------------------------------------------------ #
    def _resume(self, message: str, ctx: Session, trace: list) -> dict | None:
        p = ctx.pending
        t = norm(message)
        if has_any(t, ["annule", "laisse tomber", "oublie ca"]) and p["kind"] != "confirm":
            ctx.pending = None
            return {"reply": "D'accord, j'annule.", "cards": [], "statut": "ok", "decision": {}}
        if p["kind"] == "confirm":
            ctx.pending = None
            if has_any(t, YES):
                trace.append(self._step("Confirmation", "acceptée par l'utilisateur", time.perf_counter()))
                return self._execute(p["tool"], p["args"], ctx, trace, p["decision"], confirmed=True)
            if has_any(t, NO) or len(t.split()) <= 2:
                trace.append(self._step("Confirmation", "refusée : rien n'a été modifié", time.perf_counter()))
                return {"reply": "Très bien, je n'ai rien effacé.", "cards": [], "statut": "ok", "decision": p["decision"]}
            # une autre demande : l'action irréversible est abandonnée, la nouvelle demande est traitée
            trace.append(self._step("Confirmation", "abandonnée (nouvelle demande)", time.perf_counter()))
            return None
        # une nouvelle demande complète remplace la question en attente
        fresh = neurosym.interpret(message, ctx, None, self.use_neural, self.use_rules)
        if not fresh.ambiguous and fresh.confidence > 0.6 and fresh.intent not in ("salutation", "hors_domaine") \
                and len(message.split()) > 3:
            ctx.pending = None
            return None
        if p["kind"] == "choice":
            labels = {norm(INTENT_LABELS[i]): (i, d) for i, d in p["options"]}
            hit = fuzzy(message, list(labels), 0.5)
            if not hit:
                idx = re.search(r"\b([1-4])\b", t)
                if idx and int(idx.group(1)) <= len(p["options"]):
                    hit = norm(INTENT_LABELS[p["options"][int(idx.group(1)) - 1][0]])
            ctx.pending = None
            if not hit:
                return None
            intent, domain = labels[hit]
            from .nlu_rules import extract
            args = extract(intent, domain, p["text"], ctx)
            decision = {"intention": intent, "domaine": domain, "source": "utilisateur", "confiance": 1.0}
            trace.append(self._step("Clarification", f"l'utilisateur a choisi : {INTENT_LABELS[intent]}", time.perf_counter()))
            return self._execute(intent, args, ctx, trace, decision)
        # slot manquant : on insère la réponse dans les arguments puis on revalide
        args, slot = dict(p["args"]), p["slot"]
        value = message.strip().rstrip(".!?")
        if p["options"]:
            hit = fuzzy(value, p["options"], 0.6)
            if hit:
                value = hit
        args = _set_slot(args, slot, value)
        ctx.pending = None
        trace.append(self._step("Clarification", f"{slot} = {value}", time.perf_counter()))
        return self._execute(p["tool"], args, ctx, trace, p.get("decision", {"intention": p["tool"]}))

    def _out_of_scope(self, text, ctx, decision):
        # dernier recours : la base de connaissances a peut-être la réponse
        from . import rag
        ans = rag.answer({"question": text})
        if ans["confiance"] >= 0.35:
            decision["outil"] = "connaissances"
            return {"reply": ans["reponse"], "cards": [{"type": "rag", **ans}], "statut": "ok", "decision": decision}
        return {"reply": "Ce n'est pas dans mes compétences : je résous des problèmes de recherche, je joue, j'apprends, "
                         "j'analyse des fichiers Excel et je réponds aux questions du cours d'IA.",
                "cards": [], "statut": "hors_domaine", "decision": decision,
                "suggestions": ["Que sais-tu faire ?", "Joue au morpion contre moi"]}

    def _board_card(self, ctx):
        if ctx.game:
            from .tools import _position
            return [{"type": "board", **_position(ctx)}]
        return []

    @staticmethod
    def _step(name, detail, t0, **extra):
        return {"etape": name, "detail": detail, "ms": round((time.perf_counter() - t0) * 1000, 1), **extra}

    @staticmethod
    def _merge(outs: list[dict]) -> dict:
        if len(outs) == 1:
            return outs[0]
        out = dict(outs[-1])
        out["reply"] = "\n\n".join(f"**Étape {i}.** {o['reply']}" for i, o in enumerate(outs, 1))
        out["cards"] = [c for o in outs for c in o.get("cards", [])]
        out["statut"] = "ok" if all(o.get("statut") == "ok" for o in outs) else outs[-1].get("statut")
        out["etapes"] = [o.get("decision") for o in outs]
        return out

    def _reply(self, trace_id, text, trace, status="ok"):
        return {"trace_id": trace_id, "reply": text, "cards": [], "trace": trace, "statut": status, "decision": {}}


def _set_slot(args: dict, slot: str, value):
    if slot.startswith("params."):
        key = slot.split(".", 1)[1]
        params = dict(args.get("params") or {})
        params[key] = value
        args["params"] = params
        return args
    if slot == "problem":
        from .. import api
        hit = next((k for k, v in api.PROBLEMS.items() if norm(v["label"]) == norm(value)), None)
        args["problem"] = hit or value
    elif slot == "game":
        from .tools import GAME_ALIASES
        args["game"] = next((k for k, v in GAME_ALIASES.items() if norm(v) == norm(value)), value)
    elif slot == "preset":
        params = dict(args.get("params") or {})
        params["preset"] = value
        params.pop("tiles", None)
        args["params"] = params
    elif slot == "coup":
        args["coup"] = value
    else:
        args[slot] = value
    return args


def _fmt(args: dict) -> str:
    parts = []
    for k, v in args.items():
        if isinstance(v, dict):
            v = "{" + ", ".join(f"{a}={b}" for a, b in v.items()) + "}"
        parts.append(f"{k}={v}")
    s = ", ".join(parts)
    return s if len(s) < 160 else s[:157] + "..."


_DEFAULT: Orchestrator | None = None


def default() -> Orchestrator:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Orchestrator()
    return _DEFAULT
