"""Low-cost, schema-checked routing between graph and vector retrieval."""

import json
import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.logging import get_logger
from app.generation.llm_client import get_llm_client

logger = get_logger(__name__)


class RetrievalRoute(StrEnum):
    GRAPH = "graph"
    VECTOR = "vector"
    BOTH = "both"


class GraphQueryType(StrEnum):
    CONNECTIONS = "connections"
    PATHS = "paths"
    COMPARISON = "comparison"
    AGGREGATION = "aggregation"


class RoutingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: RetrievalRoute
    confidence: float = Field(ge=0.0, le=1.0)
    graph_query_type: GraphQueryType = GraphQueryType.CONNECTIONS
    reason: str = Field(min_length=1, max_length=160)
    low_confidence_fallback: bool = False


_ROUTER_SYSTEM_PROMPT = """Classify a question for retrieval. Return JSON only.
Routes: graph for connections, multi-hop chains, comparisons of entities, and relationship counts;
vector for definitions, policy lookup, or a single factual passage; both if uncertain.

Examples:
Q: What depends on Redis? -> {"route":"graph","confidence":0.94,"graph_query_type":"connections","reason":"dependency connection","low_confidence_fallback":false}
Q: Compare FastAPI and Django dependencies -> {"route":"graph","confidence":0.89,"graph_query_type":"comparison","reason":"entity comparison","low_confidence_fallback":false}
Q: What is the incident retention policy? -> {"route":"vector","confidence":0.92,"graph_query_type":"connections","reason":"policy lookup","low_confidence_fallback":false}
Q: How do the API and database relate? -> {"route":"both","confidence":0.55,"graph_query_type":"connections","reason":"ambiguous mixed question","low_confidence_fallback":true}
"""


class RetrievalRouter:
    async def decide(self, question: str) -> RoutingDecision:
        if not settings.retrieval_router_enabled:
            return RoutingDecision(route=RetrievalRoute.BOTH, confidence=0.0, reason="router disabled", low_confidence_fallback=True)
        try:
            result = await get_llm_client().generate(
                [{"role": "system", "content": _ROUTER_SYSTEM_PROMPT}, {"role": "user", "content": f"Q: {question}"}],
                temperature=0,
                max_tokens=settings.retrieval_router_max_tokens,
            )
            decision = RoutingDecision.model_validate_json(_extract_json(result.text))
        except Exception as exc:
            logger.warning("Retrieval router failed; applying heuristic fallback", error=str(exc))
            decision = self._heuristic(question)

        if decision.confidence < settings.retrieval_router_confidence_threshold:
            decision.route = RetrievalRoute.BOTH
            decision.low_confidence_fallback = True
        return decision

    @staticmethod
    def _heuristic(question: str) -> RoutingDecision:
        normalized = question.casefold()
        graph_words = ("depend", "connect", "relationship", "related", "path", "chain", "compare", "between", "most", "count")
        route = RetrievalRoute.GRAPH if any(word in normalized for word in graph_words) else RetrievalRoute.VECTOR
        query_type = GraphQueryType.PATHS if any(word in normalized for word in ("path", "chain")) else GraphQueryType.CONNECTIONS
        return RoutingDecision(route=route, confidence=0.45, graph_query_type=query_type, reason="heuristic fallback", low_confidence_fallback=True)


def _extract_json(value: str) -> str:
    match = re.search(r"\{.*\}", value, flags=re.DOTALL)
    if not match:
        raise ValueError("Router response did not contain JSON")
    return match.group(0)


_router: RetrievalRouter | None = None


def get_retrieval_router() -> RetrievalRouter:
    global _router
    if _router is None:
        _router = RetrievalRouter()
    return _router
