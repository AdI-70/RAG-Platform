"""Safe graph retrieval using parameterized templates, never model-produced Cypher."""

from app.core.logging import get_logger
from app.graph.store import Neo4jGraphStore
from app.retrieval.pgvector import get_pgvector_searcher
from app.retrieval.router import GraphQueryType

logger = get_logger(__name__)


class GraphRetriever:
    async def retrieve(self, *, question: str, tenant_id: str, user_roles: list[str], sensitivity_labels: list[str], query_type: GraphQueryType, top_k: int):
        graph = Neo4jGraphStore()
        try:
            entity_ids = graph.find_question_entities(tenant_id, question)
            if not entity_ids:
                return []
            facts = graph.query_evidence(tenant_id, entity_ids, query_type.value, top_k)
        except Exception as exc:
            logger.warning("Graph retrieval unavailable", error=str(exc))
            return []
        finally:
            graph.close()
        facts_by_chunk: dict[str, list[str]] = {}
        for fact in facts:
            statement = _render_graph_fact(fact)
            for chunk_id in fact.get("source_chunk_ids") or []:
                facts_by_chunk.setdefault(chunk_id, []).append(statement)
        candidates = await get_pgvector_searcher().chunks_by_ids(list(facts_by_chunk), tenant_id, user_roles, sensitivity_labels)
        for candidate in candidates:
            candidate.metadata["graph_facts"] = facts_by_chunk.get(candidate.chunk_id, [])
        return candidates[:top_k]


def _render_graph_fact(fact: dict) -> str:
    """Render a traversal relation as prose before it is given to the answer model."""
    relation = str(fact["relationship_type"]).replace("_", " ").lower()
    return f"{fact['source_name']} {relation} {fact['target_name']}."


_graph_retriever: GraphRetriever | None = None


def get_graph_retriever() -> GraphRetriever:
    global _graph_retriever
    if _graph_retriever is None:
        _graph_retriever = GraphRetriever()
    return _graph_retriever
