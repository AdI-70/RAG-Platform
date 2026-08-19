"""Entity canonicalisation and embedding-based entity resolution."""

import re
from dataclasses import dataclass

from app.core.config import settings


def normalize_entity_name(name: str) -> str:
    """Normalise superficial spelling differences without destroying meaningful tokens."""
    value = name.casefold().replace("corporation", "corp").replace("company", "co")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


@dataclass(frozen=True)
class ResolvedEntity:
    canonical_name: str
    entity_type: str
    aliases: list[str]
    embedding: list[float]


class EntityResolver:
    """Exact aliases first, then same-type cosine similarity above a tuned threshold."""

    def __init__(self) -> None:
        self._model = None

    def _embed(self, name: str) -> list[float]:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
        return list(next(iter(self._model.embed([name]))))

    def resolve(self, name: str, entity_type: str, candidates: list[dict]) -> ResolvedEntity:
        normalized = normalize_entity_name(name)
        for candidate in candidates:
            aliases = candidate.get("aliases", [])
            if normalized in {normalize_entity_name(alias) for alias in aliases}:
                return ResolvedEntity(candidate["canonical_name"], entity_type, sorted(set(aliases + [name])), candidate["embedding"])

        embedding = self._embed(name)
        best = None
        for candidate in candidates:
            vector = candidate.get("embedding")
            if not vector or len(vector) != len(embedding):
                continue
            similarity = sum(a * b for a, b in zip(embedding, vector))
            if similarity >= settings.graph_entity_similarity_threshold and (best is None or similarity > best[0]):
                best = (similarity, candidate)
        if best:
            candidate = best[1]
            aliases = sorted(set(candidate.get("aliases", []) + [name]))
            return ResolvedEntity(candidate["canonical_name"], entity_type, aliases, candidate["embedding"])
        return ResolvedEntity(name, entity_type, [name], embedding)
