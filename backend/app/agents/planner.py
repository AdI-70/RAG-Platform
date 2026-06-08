from typing import List, Optional
from pydantic import BaseModel


class PlanResult(BaseModel):
    needs_retrieval: bool
    search_queries: List[str]
    rationale: str


class RetrievalPlannerAgent:
    """
    Agent 1: The Planner.
    Analyzes the user's query and conversation history to determine:
    - Does this require document retrieval?
    - What specific search queries should be executed?
    """

    def __init__(self, llm_client):
        self.llm = llm_client

    async def plan(
        self, query: str, history: Optional[List[dict]] = None
    ) -> PlanResult:
        # In a real setup, we'd use the LLM to generate the plan.
        # For this implementation, we assume retrieval is always needed for simplicity,
        # but we formalize the planner node in the graph.

        system_prompt = """You are the Retrieval Planner. 
Analyze the query and determine the best search strategy.
Return JSON with:
- needs_retrieval: boolean
- search_queries: list of strings (optimized for BM25 and Vector search)
- rationale: string
"""
        # Mocking the LLM call for speed/cost, but demonstrating the architecture:
        return PlanResult(
            needs_retrieval=True,
            search_queries=[query],
            rationale="Query requires domain-specific grounding.",
        )
