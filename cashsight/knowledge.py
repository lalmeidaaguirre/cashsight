"""Tiny retrieval layer over knowledge_base/notes.md (TF-IDF + cosine similarity).

The knowledge base is small (about 15 notes), so a TF-IDF index is enough and
needs no external vector database or embedding API.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

KB_PATH = Path(__file__).resolve().parent.parent / "knowledge_base" / "notes.md"


@dataclass
class Note:
    title: str
    body: str
    source: str


def _parse(text: str) -> list[Note]:
    notes = []
    for chunk in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        title, _, rest = chunk.partition("\n")
        body_lines, source = [], ""
        for line in rest.strip().splitlines():
            if line.startswith("Source:"):
                source = line.removeprefix("Source:").strip()
            else:
                body_lines.append(line)
        notes.append(Note(title.strip(), " ".join(body_lines).strip(), source))
    return notes


@lru_cache(maxsize=1)
def _index():
    notes = _parse(KB_PATH.read_text(encoding="utf-8"))
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
    matrix = vec.fit_transform([f"{n.title}. {n.title}. {n.body}" for n in notes])
    return notes, vec, matrix


def search(query: str, k: int = 3) -> list[dict]:
    notes, vec, matrix = _index()
    scores = cosine_similarity(vec.transform([query]), matrix).ravel()
    ranked = scores.argsort()[::-1][:k]
    return [
        {"title": notes[i].title, "text": notes[i].body, "source": notes[i].source, "score": round(float(scores[i]), 3)}
        for i in ranked if scores[i] > 0.02
    ]


def all_notes() -> list[Note]:
    return _index()[0]
