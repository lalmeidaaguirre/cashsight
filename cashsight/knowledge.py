"""Tiny retrieval layer over the knowledge base (TF-IDF + cosine similarity).

knowledge_base/notes.md holds rules and guidelines; knowledge_base/playbooks.md holds
the cost playbooks used for category recommendations. The knowledge base is small
(about 20 notes), so a TF-IDF index is enough and needs no external vector database
or embedding API.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

KB_DIR = Path(__file__).resolve().parent.parent / "knowledge_base"
KB_PATH = KB_DIR / "notes.md"
PLAYBOOK_PATH = KB_DIR / "playbooks.md"


@dataclass
class Note:
    title: str
    body: str
    source: str
    applies_to: str = ""
    actions: tuple[str, ...] = ()


def _parse(text: str) -> list[Note]:
    notes = []
    for chunk in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        title, _, rest = chunk.partition("\n")
        body_lines, actions, source, applies = [], [], "", ""
        for line in rest.strip().splitlines():
            if line.startswith("Source:"):
                source = line.removeprefix("Source:").strip()
            elif line.startswith("Applies to:"):
                applies = line.removeprefix("Applies to:").strip()
            elif line.startswith("- "):
                actions.append(line[2:].strip())
                body_lines.append(line[2:].strip())
            else:
                body_lines.append(line)
        notes.append(Note(title.strip(), " ".join(body_lines).strip(), source, applies, tuple(actions)))
    return notes


@lru_cache(maxsize=1)
def _index():
    notes = [n for path in (KB_PATH, PLAYBOOK_PATH) if path.exists()
             for n in _parse(path.read_text(encoding="utf-8"))]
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


def playbook(area: str) -> Note | None:
    """The playbook note whose `Applies to:` line names this cost area."""
    return next((n for n in all_notes() if n.applies_to.lower() == area.lower()), None)
