"""Outils de texte partagés par les couches neuronale et symbolique.

Normalisation (minuscules, sans accents, apostrophes unifiées), découpage,
correspondance approximative (fautes de frappe) et lecture des nombres écrits
en lettres. Aucune dépendance externe.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

WORD_NUMBERS = {
    "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
    "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30,
    "cent": 100, "mille": 1000,
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def norm(text: str) -> str:
    """'Résous l’équation  5x−7=8 !' -> "resous l'equation 5x-7=8 !" """
    t = strip_accents(text).lower()
    t = t.replace("’", "'").replace("`", "'").replace("−", "-").replace("×", "*").replace("÷", "/")
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9*]+", norm(text))


def has_any(text_norm: str, words) -> bool:
    """Vrai si l'un des mots / expressions apparaît comme mot entier."""
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text_norm) for w in words)


def fuzzy(word: str, choices, cutoff: float = 0.78) -> str | None:
    """Meilleure correspondance approximative de `word` parmi `choices` (insensible aux accents)."""
    if not word:
        return None
    table = {norm(c): c for c in choices}
    w = norm(word)
    if w in table:
        return table[w]
    hit = difflib.get_close_matches(w, list(table), n=1, cutoff=cutoff)
    return table[hit[0]] if hit else None


def close_matches(word: str, choices, n: int = 3, cutoff: float = 0.5) -> list[str]:
    table = {norm(c): c for c in choices}
    return [table[h] for h in difflib.get_close_matches(norm(word), list(table), n=n, cutoff=cutoff)]


def numbers_in(text: str) -> list[float]:
    """Nombres (chiffres) d'un texte, dans l'ordre."""
    return [float(x.replace(",", ".")) for x in re.findall(r"(?<![a-z])-?\d+(?:[.,]\d+)?", norm(text))]


def word_number(word: str) -> int | None:
    w = norm(word)
    if w.isdigit():
        return int(w)
    return WORD_NUMBERS.get(w)


def clean_num(v: float):
    return int(v) if float(v).is_integer() else v
