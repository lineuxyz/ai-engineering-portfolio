"""Small text helpers: accent folding, tokenising and slugs."""

from __future__ import annotations

import re
import unicodedata

WORD = re.compile(r"[a-z0-9]+")

# Function words that carry no retrieval signal. Kept short on purpose.
STOPWORDS = frozenset(
    """a o as os um uma uns umas de do da dos das em no na nos nas por para com sem sob sobre
    e ou que se ao aos ha foi ser sao sua seu suas seus como mais mas ja nao tem ter pode posso
    qual quais quando onde quem eu me meu minha esta este isso essa esse ate entre""".split()
)


def fold_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def tokenize(text: str) -> list[str]:
    """Lowercase, accent-free word tokens without stopwords."""
    words = WORD.findall(fold_accents(text).lower())
    return [word for word in words if word not in STOPWORDS]


def slugify(text: str) -> str:
    slug = "-".join(WORD.findall(fold_accents(text).lower()))
    return slug or "x"
