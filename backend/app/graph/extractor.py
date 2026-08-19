"""Schema-validated Claude extraction with bounded retries and a disk cache."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.core.config import settings
from app.core.logging import get_logger
from app.graph.ontology import ENTITY_TYPES, RELATIONSHIP_TYPES
from app.graph.schemas import ChunkExtraction

logger = get_logger(__name__)


@dataclass(frozen=True)
class ExtractionBudget:
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float


def estimate_extraction_cost(chunks: Iterable[dict]) -> ExtractionBudget:
    """Estimate cost before a provider call; token estimates are intentionally conservative."""
    chunk_list = list(chunks)
    text_chars = sum(len(chunk["text"]) for chunk in chunk_list)
    input_tokens = max(1, text_chars // 3)  # docs text plus extraction prompt
    # An extraction has bounded output.  This remains conservative for short chunks
    # while avoiding a cost estimate that grows quadratically with document length.
    output_tokens = max(250, len(chunk_list) * min(1024, settings.graph_extraction_max_output_tokens))
    cost = (
        input_tokens / 1_000_000 * settings.graph_extraction_input_cost_per_million
        + output_tokens / 1_000_000 * settings.graph_extraction_output_cost_per_million
    )
    return ExtractionBudget(input_tokens, output_tokens, cost)


class ClaudeGraphExtractor:
    """Extract only ontology-approved facts; invalid provider output is retried."""

    def __init__(self) -> None:
        self._client = None

    def _get_client(self):
        if self._client is None:
            if not settings.anthropic_api_key:
                raise RuntimeError("ANTHROPIC_API_KEY is required when graph extraction is enabled")
            from anthropic import Anthropic

            self._client = Anthropic(api_key=settings.anthropic_api_key)
        return self._client

    def extract(self, chunk_id: str, text: str) -> ChunkExtraction:
        prompt = (
            "Extract a small factual knowledge graph from the source chunk. Only return facts "
            "explicitly stated in the source; do not infer. Return JSON matching the provided "
            "schema. Every relationship endpoint must be included in entities.\n\n"
            f"Allowed entity types: {', '.join(ENTITY_TYPES)}.\n"
            f"Allowed relationship types: {', '.join(RELATIONSHIP_TYPES)}.\n"
            "Required JSON shape: {\"source_chunk_id\": string, \"entities\": "
            "[{\"canonical_name\": string, \"entity_type\": allowed entity type}], "
            "\"relationships\": [{\"source_canonical_name\": string, \"source_type\": "
            "allowed entity type, \"target_canonical_name\": string, \"target_type\": "
            "allowed entity type, \"relationship_type\": allowed relationship type, "
            "\"confidence\": number from 0 to 1, \"evidence\": short exact supporting text}]}.\n"
            f"source_chunk_id must be exactly: {chunk_id}\n\n"
            f"SOURCE CHUNK:\n{text}"
        )
        last_error: Exception | None = None
        for attempt in range(1, settings.graph_extraction_max_retries + 1):
            try:
                response = self._get_client().messages.create(
                    model=settings.anthropic_graph_model,
                    max_tokens=settings.graph_extraction_max_output_tokens,
                    temperature=0,
                    system="You are a precise information extraction system. Output JSON only.",
                    messages=[{"role": "user", "content": prompt}],
                )
                raw_json = response.content[0].text
                result = ChunkExtraction.model_validate_json(raw_json)
                if result.source_chunk_id != chunk_id:
                    raise ValueError("Provider returned a mismatched source_chunk_id")
                return result
            except Exception as exc:  # provider errors and schema failures are both retryable
                last_error = exc
                logger.warning("Graph extraction attempt failed", chunk_id=chunk_id, attempt=attempt, error=str(exc))
        raise RuntimeError(f"Graph extraction failed for chunk {chunk_id}") from last_error


class ExtractionCache:
    """Caches a whole document's validated extraction by its SHA-256 content hash."""

    def __init__(self) -> None:
        self._directory = Path(settings.graph_extraction_cache_path)

    def load(self, document_hash: str) -> list[ChunkExtraction] | None:
        path = self._directory / f"{document_hash}.json"
        if not path.exists():
            return None
        return [ChunkExtraction.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]

    def save(self, document_hash: str, results: list[ChunkExtraction]) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{document_hash}.json"
        path.write_text(json.dumps([item.model_dump() for item in results]), encoding="utf-8")
