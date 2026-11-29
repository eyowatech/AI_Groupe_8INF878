"""Assistant AUSSI dans le terminal (même orchestrateur que l'interface web)."""

from __future__ import annotations

import re
import textwrap

from .orchestrator import Orchestrator

B, D, C, G, Y, M, R = "\033[1m", "\033[2m", "\033[36m", "\033[32m", "\033[33m", "\033[35m", "\033[0m"


def _md(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", B + r"\1" + R, text)
    return re.sub(r"(^|\s)_(.+?)_(?=\s|$)", r"\1" + D + r"\2" + R, text)


def show(res: dict, trace: bool = False):
    print()
    for para in res["reply"].split("\n\n"):
        print(textwrap.fill(_md(para), 100, initial_indent="  ", subsequent_indent="  "))
    for card in res.get("cards", []):
        if card.get("type") == "board":
            print(textwrap.indent(card["plateau"], "    "))
        elif card.get("type") == "solution" and card.get("steps") and len(card["steps"]) <= 40:
            for s in card["steps"][1:]:
                print(f"    {D}{s['depth']:>3}.{R} {s['action']}")
        elif card.get("telechargement"):
            print(f"    {G}→ fichier : donnees/fichiers/{card['fichier']}{R}")
    d = res.get("decision") or {}
    if d.get("outil"):
        print(f"  {D}[{d['outil']} · {d.get('source')} · confiance {d.get('confiance')} · {res.get('latence_ms')} ms]{R}")
    if trace:
        for t in res.get("trace", []):
            print(f"  {M}{t['etape']:<13}{R} {D}{t['ms']:>7} ms{R}  {t['detail']}")
    opts = (res.get("pending") or {}).get("options") or res.get("suggestions") or []
    if opts:
        print(f"  {Y}↳ " + "  |  ".join(opts[:5]) + R)
    print()


def repl(user: str = "defaut", trace: bool = False):
    orch = Orchestrator()
    print(f"{B}{C}AUSSI{R} — assistant neurosymbolique. Écris ta demande (« aide », « quitter »).\n")
    while True:
        try:
            msg = input(f"{B}vous ›{R} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if msg.lower() in ("quitter", "exit", "quit", "q"):
            break
        if msg == "/trace":
            trace = not trace
            print(f"  trace {'activée' if trace else 'désactivée'}")
            continue
        show(orch.handle(msg, "terminal", user), trace)
