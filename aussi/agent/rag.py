"""RAG : réponses fondées sur des documents, avec citations.

Corpus : `connaissances/*.md` (notes de cours), README et rapports d'AUSSI,
et les faits mémorisés de l'utilisateur. Découpage par section Markdown,
indexation BM25 (Okapi, k1 = 1,5, b = 0,75) sur des termes normalisés
(sans accents, mots vides retirés, racinisation légère du français).

Réponse : les phrases les plus pertinentes des meilleurs passages, chacune
suivie de sa source [n] (extractif : aucune hallucination possible). Si un LLM
est configuré, il peut reformuler à partir de ces seuls passages (génératif
ancré), et la réponse garde les citations.

Un seuil de pertinence permet de dire « je ne sais pas » plutôt que d'inventer.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .text import norm

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [ROOT / "connaissances", ROOT / "README.md", ROOT / "RAPPORT.md", ROOT / "RAPPORT_TP2.md",
           ROOT / "RAPPORT_PROJET.md"]

STOP = set("""a au aux avec ce ces cet cette d dans de des du elle en est et etre il ils je l la le les leur lui
ma mais me meme mes moi mon n ne nos notre nous on ou par pas pour qu que qui s sa se ses son sur t ta te
tes toi ton tu un une vos votre vous y c j m qu est sont ete plus tres tout tous fait faire peut quoi quel
quelle quels quelles comment pourquoi explique expliquer definition dis moi c'est qu'est ce cela ca
fonctionne fonctionnement marche sert utilise veut dire signifie avoir""".split())


def stem(w: str) -> str:
    for suf in ("ements", "ement", "ations", "ation", "iques", "ique", "ites", "ite", "eurs", "eur", "euses", "euse",
                "ables", "able", "istes", "iste", "aux", "es", "s", "e"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def terms(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9*]+", norm(text))
    return [stem(w) for w in words if w not in STOP and len(w) > 1]


@dataclass
class Passage:
    id: int
    source: str
    title: str
    text: str


class KnowledgeBase:
    def __init__(self, extra_facts: list[str] | None = None):
        self.passages: list[Passage] = []
        for src in SOURCES:
            files = sorted(src.glob("*.md")) if src.is_dir() else ([src] if src.exists() else [])
            for f in files:
                self._add_markdown(f)
        for fact in extra_facts or []:
            self._add(f"mémoire utilisateur", "Fait mémorisé", fact)
        self._index()

    def _add(self, source, title, text):
        text = text.strip()
        if len(text.split()) >= 8 or source.startswith("mémoire"):
            self.passages.append(Passage(len(self.passages), source, title, text))

    def _add_markdown(self, path: Path):
        rel = path.relative_to(ROOT).as_posix()
        title, buf = path.stem, []
        in_code = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("```"):
                in_code = not in_code
                continue
            if in_code or line.startswith("|") or line.startswith("<"):
                continue
            if line.startswith("#"):
                self._chunk(rel, title, " ".join(buf))
                title, buf = line.lstrip("#").strip(), []
            else:
                buf.append(line.strip())
        self._chunk(rel, title, " ".join(buf))

    def _chunk(self, rel, title, text, size=140):
        words = text.split()
        for i in range(0, len(words), size):
            self._add(rel, title, " ".join(words[i:i + size]))

    def _index(self, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(terms((p.title + " ") * 3 + p.text)) for p in self.passages]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lens) / max(1, len(self.lens))
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 4) -> list[tuple[float, Passage]]:
        q = terms(query)
        scores = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            if s > 0:
                scores.append((s, self.passages[i]))
        scores.sort(key=lambda x: -x[0])
        return scores[:k]


_KB: KnowledgeBase | None = None


def knowledge_base(facts: list[str] | None = None, refresh: bool = False) -> KnowledgeBase:
    global _KB
    if _KB is None or refresh or facts:
        _KB = KnowledgeBase(facts)
    return _KB


def answer(req: dict, llm=None) -> dict:
    """req = {question, faits?} -> {reponse, sources, passages, confiance}"""
    question = req.get("question", "").strip()
    if not question:
        raise ValueError("Quelle est la question ?")
    kb = knowledge_base(req.get("faits"))
    hits = kb.search(question, k=4)
    if not hits or hits[0][0] < 2.0:
        return {"question": question, "reponse": "Je ne trouve rien de fiable à ce sujet dans ma base de connaissances "
                "(cours, rapports, documentation d'AUSSI). Je préfère ne pas inventer.",
                "sources": [], "passages": [], "confiance": 0.0}
    q = set(terms(question))
    top = hits[0][0]
    kept = [(s, p) for s, p in hits if s >= 0.45 * top][:3]
    # phrases les plus pertinentes, pondérées par le score de leur passage
    cands = []
    for rank, (ps, p) in enumerate(kept, start=1):
        for i, st in enumerate(re.split(r"(?<=[.!?])\s+", p.text)):
            if "«" in st or "](" in st or len(st.split()) < 5:
                continue
            overlap = len(q & set(terms(st))) / max(1, len(q))
            lead = rank == 1 and i < 3          # les définitions ouvrent la section
            if overlap > 0 or lead:
                cands.append((overlap * (ps / top) + (0.15 if rank == 1 else 0) + (0.3 if lead else 0), rank, i, st))
    best = sorted(cands, reverse=True)[:3]
    picked = [(st, r) for _, r, i, st in sorted(best, key=lambda t: (t[1], t[2]))]
    text = " ".join(f"{st} [{r}]" for st, r in picked)
    sources = [{"n": r, "source": p.source, "section": p.title, "score": round(s, 2)} for r, (s, p) in enumerate(kept, 1)]
    out = {"question": question, "reponse": text, "sources": sources,
           "passages": [{"n": r, "texte": p.text[:600]} for r, (s, p) in enumerate(kept, 1)],
           "confiance": round(min(1.0, top / 12), 2), "mode": "extractif"}
    if llm is not None:
        ctx = "\n\n".join(f"[{r}] ({p.source} — {p.title}) {p.text}" for r, (s, p) in enumerate(kept, 1))
        gen = llm.complete(
            "Tu es AUSSI. Réponds en français, en 3 phrases au plus, UNIQUEMENT à partir des passages fournis, "
            "et cite-les avec [n]. Si les passages ne suffisent pas, dis-le.",
            f"Passages :\n{ctx}\n\nQuestion : {question}")
        if gen and "[" in gen:
            out["reponse"], out["mode"] = gen.strip(), "génératif ancré"
    return out
