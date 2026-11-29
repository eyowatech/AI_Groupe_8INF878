"""Arbitre NEUROSYMBOLIQUE : de la phrase à un appel d'outil cohérent.

    phrase ──► MLP (neuronal)  : P(intention), P(domaine)   ─┐
          └──► règles (symbolique) : scores + preuves + contexte ─┤
                                                               ▼
              fusion sous CONTRAINTES (intention ↔ domaine compatibles)
                                                               ▼
        décision sûre ? ── non ──► LLM (choix fermé) ou question à l'utilisateur
               │ oui
               ▼
     extraction symbolique des paramètres ──► validation symbolique (tools.validate)
               ▼
                         exécution par un solveur exact

Pourquoi cette combinaison ?
  * le neuronal généralise (fautes, synonymes, tournures jamais vues) mais
    ne garantit rien et ne voit pas le contexte ;
  * le symbolique est exact, explicable et connaît le contexte et le domaine,
    mais il est fragile hors de son lexique ;
  * la fusion pondérée + l'espace de décision CONTRAINT (seules les paires
    intention/domaine compatibles sont candidates) + la validation finale font
    qu'une combinaison incohérente (« entraîner le Q-learning au taquin »,
    ville inexistante, coup illégal) n'est JAMAIS exécutée : elle est réparée
    ou transformée en question.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import nlu_neural, nlu_rules
from .nlu_rules import COMPATIBLE, DOMAINS, INTENTS

W_SYM, W_NN = 0.55, 0.45          # poids de fusion (règles légèrement favorisées : exactes quand elles se déclenchent)
ACCEPT = 0.42                      # confiance minimale pour agir sans demander
MARGIN = 0.10                      # écart minimal avec la 2e intention

INTENT_LABELS = {
    "resoudre": "Résoudre un problème de recherche", "comparer": "Comparer les stratégies",
    "verifier_heuristique": "Vérifier une heuristique", "partie_demarrer": "Jouer une partie contre AUSSI",
    "partie_jouer": "Jouer un coup", "jeu_conseil": "Conseiller un coup", "jeu_match": "Match IA contre IA",
    "jeu_tournoi": "Lancer un tournoi", "rl_entrainer": "Entraîner l'agent par renforcement",
    "excel_lire": "Lire un fichier Excel", "excel_calculer": "Calculer sur un fichier Excel",
    "excel_colonne": "Ajouter une colonne Excel", "excel_itineraires": "Itinéraires d'un fichier Excel",
    "excel_exporter": "Exporter le résultat vers Excel", "connaissances": "Répondre à une question de cours",
    "memoire_retenir": "Mémoriser une préférence", "memoire_consulter": "Afficher ma mémoire",
    "memoire_oublier": "Effacer ma mémoire", "aide": "Afficher l'aide", "salutation": "Saluer",
    "hors_domaine": "Hors de mes compétences",
}


@dataclass
class Interpretation:
    intent: str
    domain: str | None
    args: dict
    confidence: float
    source: str                         # contexte | fusion | regles | neuronal | llm
    candidates: list = field(default_factory=list)   # [(intention, domaine, score)]
    evidence: dict = field(default_factory=dict)
    neural: dict | None = None
    symbolic: dict | None = None
    ambiguous: bool = False
    agreement: bool | None = None

    def explain(self) -> dict:
        return {"intention": self.intent, "domaine": self.domain, "confiance": round(self.confidence, 3),
                "source": self.source, "accord_neuronal_symbolique": self.agreement,
                "neuronal": self.neural, "symbolique": self.symbolic, "preuves": self.evidence,
                "candidats": [{"intention": i, "domaine": d, "score": round(s, 3)} for i, d, s in self.candidates[:4]]}


def _domains_for(intent):
    return COMPATIBLE.get(intent)


def interpret(message: str, ctx=None, llm=None, use_neural: bool = True, use_rules: bool = True) -> Interpretation:
    reading = nlu_rules.read(message, ctx) if use_rules else nlu_rules.Reading({}, None)
    # 1. Le CONTEXTE de conversation est symbolique et prioritaire (le réseau ne le voit pas)
    if reading.followup:
        return Interpretation(reading.followup, None, reading.followup_args or {}, 0.95, "contexte",
                              evidence=reading.evidence, symbolic={"intention": reading.followup})

    model = nlu_neural.model() if use_neural else None
    pi, pd = model.predict(message) if model else (None, None)

    # Contrôle de cohérence des deux têtes du réseau : une intention qui EXIGE un domaine
    # (résoudre, jouer...) prédite avec le domaine « aucun » est logiquement impossible.
    # Ce désaccord interne signale une phrase hors distribution : le réseau n'est pas fiable ici.
    incoherent = False
    if pi:
        nb, db = max(pi, key=pi.get), max(pd, key=pd.get)
        incoherent = nb in COMPATIBLE and "aucun" not in COMPATIBLE[nb] and db == "aucun" and pd[db] >= 0.6
        if incoherent and use_rules:
            if not reading.intents and not reading.domain:
                return Interpretation("hors_domaine", None, {}, round(pd[db], 3), "fusion", [], reading.evidence,
                                      {"intention": nb, "p": round(pi[nb], 3), "domaine": db, "p_domaine": round(pd[db], 3)},
                                      {"intention": None, "score": 0, "domaine": None}, agreement=False)
            pi = pd = None   # on écarte le réseau : décision par les règles seules

    ranked = sorted(reading.intents.items(), key=lambda kv: -kv[1])
    sym_top = ranked[0][0] if ranked else None
    sym_margin = ranked[0][1] - (ranked[1][1] if len(ranked) > 1 else 0) if ranked else 0

    # 2. Fusion sous contraintes : score de chaque paire (intention, domaine) compatible
    cands = []
    for intent in INTENTS:
        s = reading.intents.get(intent, 0.0)
        p = pi.get(intent, 0.0) if pi else None
        if p is None:
            si = s
        elif not use_rules:
            si = p
        else:
            si = W_SYM * s + W_NN * p
            if s > 0.3 and p > 0.3:            # les deux composantes s'accordent : bonus
                si = min(1.0, si + 0.15)
            elif s >= 0.85 and intent == sym_top and sym_margin >= 0.4:
                si = min(1.0, si + 0.15)        # règle catégorique (preuve lexicale forte et isolée)
        if si <= 0.02:
            continue
        doms = _domains_for(intent)
        if not doms:
            cands.append((intent, None, si))
            continue
        for d in doms:
            ds = 1.0 if reading.domain == d else 0.0
            dn = pd.get(d, 0.0) if pd else None
            dsc = ds if dn is None else (dn if not use_rules else 0.5 * ds + 0.5 * dn)
            cands.append((intent, d, si * (0.35 + 0.65 * dsc)))
    cands.sort(key=lambda c: -c[2])
    nn_best = max(pi, key=pi.get) if pi else None

    sym_best = max(reading.intents, key=reading.intents.get) if reading.intents else None
    nn_best = max(pi, key=pi.get) if pi else None
    neural = {"intention": nn_best, "p": round(pi[nn_best], 3),
              "domaine": max(pd, key=pd.get), "p_domaine": round(max(pd.values()), 3)} if pi else None
    symbolic = {"intention": sym_best, "score": round(reading.intents.get(sym_best, 0), 3) if sym_best else 0,
                "domaine": reading.domain}
    agreement = (sym_best == nn_best) if (sym_best and nn_best) else None

    if not cands:
        return Interpretation("hors_domaine", None, {}, 0.0, "fusion", [], reading.evidence, neural, symbolic,
                              ambiguous=False, agreement=agreement)

    best = cands[0]
    # Hors domaine : aucune règle ne se déclenche et le réseau reconnaît une demande étrangère.
    # Refuser poliment n'exécute aucune action : on peut l'accepter sans seuil élevé.
    if use_rules and not reading.intents and not reading.domain and pi and nn_best == "hors_domaine" and pi[nn_best] >= 0.25:
        best = ("hors_domaine", None, max(pi[nn_best], 0.5))
        return Interpretation("hors_domaine", None, {}, best[2], "fusion", cands, reading.evidence,
                              None if not pi else {"intention": nn_best, "p": round(pi[nn_best], 3),
                                                   "domaine": max(pd, key=pd.get), "p_domaine": round(max(pd.values()), 3)},
                              {"intention": None, "score": 0, "domaine": None}, agreement=None)
    second = next((c for c in cands[1:] if c[0] != best[0]), None)
    margin = best[2] - (second[2] if second else 0)
    source = ("fusion" if pi and reading.intents else "neuronal" if pi else "regles")
    if incoherent:
        neural = (neural or {}) | {"incoherent": True}
    ambiguous = best[2] < ACCEPT or (second is not None and margin < MARGIN and second[2] > 0.25)

    # 3. Ambiguïté : le LLM peut trancher, mais seulement parmi des candidats fermés et compatibles
    if ambiguous and llm is not None:
        top = []
        for c in cands:
            if c[0] not in [t[0] for t in top]:
                top.append(c)
            if len(top) == 4:
                break
        pick = llm.choose(message, {c[0]: INTENT_LABELS[c[0]] for c in top} | {"hors_domaine": INTENT_LABELS["hors_domaine"]})
        if pick:
            chosen = next((c for c in cands if c[0] == pick), (pick, None, 0.5))
            best, ambiguous, source = chosen, False, "llm"

    intent, domain, score = best
    args = nlu_rules.extract(intent, domain, message, ctx) if not ambiguous else {}
    return Interpretation(intent, domain, args, score, source, cands, reading.evidence, neural, symbolic,
                          ambiguous=ambiguous, agreement=agreement)


def options_for(interp: Interpretation, k: int = 3) -> list[tuple[str, str | None]]:
    seen, out = set(), []
    for i, d, s in interp.candidates:
        if i in seen or i in ("hors_domaine", "salutation"):
            continue
        seen.add(i)
        out.append((i, d))
        if len(out) == k:
            break
    return out
