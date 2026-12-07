"""Offline glossary: the text files in docs/, matched exactly by term or alias.

The same files are indexed by Rasa's EnterpriseSearchPolicy (fuzzy, embedding-based, used when no
session is running). This module gives side questions during a session the same offline answers
without any API call.
"""
from functools import lru_cache
from pathlib import Path
import re

DOCS = Path(__file__).resolve().parents[1] / "docs"


def _key(text):
    """'Hitboxes', 'hit-box' and 'hitbox' all compare equal enough: lower-case words, plural 's' dropped."""
    words = re.sub(r"[^a-z0-9 ]", " ", text.lower().replace("-", " ")).split()
    return " ".join(word[:-1] if word.endswith("s") and not word.endswith("ss") else word for word in words)


@lru_cache(maxsize=1)
def _entries():
    entries = {}
    for path in sorted(DOCS.glob("*.txt")):
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        title, aliases, body = lines[0].lstrip("# ").strip(), [], []
        for line in lines[1:]:
            if line.lower().startswith("also called:"):
                aliases = [alias.strip() for alias in line.split(":", 1)[1].split(",") if alias.strip()]
            else:
                body.append(line)
        entry = {"title": title, "text": "\n".join(body).strip()}
        for name in (title, *aliases):
            entries.setdefault(_key(name), entry)
    return entries


def lookup(term):
    """{'title', 'text'} for a curated term or alias, else None."""
    return _entries().get(_key(term))
