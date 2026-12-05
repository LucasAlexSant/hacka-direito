import re
import unicodedata

from pydantic import BaseModel


class Mention(BaseModel):
    section: str
    excerpt: str
    page: int | None = None


def _fold_with_offsets(text):
    characters, offsets = [], []
    for index, character in enumerate(text):
        for folded in unicodedata.normalize("NFD", character.casefold()):
            if not unicodedata.combining(folded):
                characters.append(folded)
                offsets.append(index)
    return "".join(characters), offsets


def _entity_pattern(node):
    aliases = [node["label"]]
    if node["type"] != "Person":
        aliases.append(node["id"])
    patterns = []
    for alias in sorted(set(aliases), key=len, reverse=True):
        folded, _ = _fold_with_offsets(" ".join(alias.split()))
        if folded:
            patterns.append(re.escape(folded).replace(r"\ ", r"\s+")
                            .replace(r"\-", r"\s*[-‐‑‒–—−]\s*"))
    if patterns:
        return re.compile(r"(?<![^\W_])(?:" + "|".join(patterns) + r")(?![^\W_])")
    return None


def entity_mentions(nodes, sections, section_pages):
    """Return the first textual match per entity and section, preserving the source text."""
    patterns = {}
    for node in nodes:
        if node["type"] in {"Supplier", "Contract", "Person"}:
            pattern = _entity_pattern(node)
            if pattern is not None:
                patterns[node["id"]] = pattern

    matches = {}
    for section, text in sections.items():
        folded, offsets = _fold_with_offsets(text)
        for entity, pattern in patterns.items():
            match = pattern.search(folded)
            if not match:
                continue
            start = offsets[match.start()]
            end = offsets[match.end() - 1] + 1
            excerpt = text[max(0, start - 100):end + 100].strip()
            matches.setdefault(entity, []).append(Mention(section=section, excerpt=excerpt,
                                                         page=section_pages.get(section)))
    return matches
