"""
Full generation pipeline:
retrieval results → prompt → LLM → citation extraction → safety check → audit log
"""

import time
from dataclasses import dataclass, field
from typing import List, Optional
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import scrub_pii
from app.db.models import Answer, AuditLog
from app.generation.citations import (
    Citation,
    CitationResult,
    extract_and_verify_citations,
    format_sources_section,
    is_insufficient_context_response,
)
from app.generation.llm_client import GenerationResult, get_llm_client
from app.generation.prompt_builder import build_prompt
from app.generation.safety import SafetyCheckResult, check_output_safety
from app.retrieval.search import RetrievalCandidate
from app.retrieval.pipeline import RetrievalResult

logger = get_logger(__name__)


@dataclass
class GenerationRequest:
    query: str
    retrieval_result: RetrievalResult
    user_id: str
    tenant_id: str
    conversation_history: Optional[List[dict]] = None
    use_pro_model: bool = False
    debug: bool = False
    model_provider: str = "auto"


@dataclass
class GenerationResponse:
    answer_id: str
    answer_text: str
    citations: List[Citation]
    is_grounded: bool
    is_insufficient: bool
    model_used: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int
    safety_warnings: List[str] = field(default_factory=list)
    blocked: bool = False
    block_reason: str = ""


class GenerationPipeline:
    """
    Orchestrates the complete answer generation pipeline.
    """

    async def generate(
        self,
        request: GenerationRequest,
        db: AsyncSession,
    ) -> GenerationResponse:
        """
        Generate a grounded, cited answer from retrieval results.

        Pipeline:
        1. Check if retrieval found anything
        2. Build injection-resistant prompt
        3. Generate with primary LLM (or Pro for complex queries)
        4. Extract and verify citations
        5. Run output safety checks
        6. Persist answer + audit log
        7. Return response
        """
        t0 = time.perf_counter()
        answer_id = str(uuid4())

        chunks = request.retrieval_result.chunks

        # Instantiate Agents
        from app.agents.guard import PolicyGuardAgent
        from app.agents.composer import AnswerComposerAgent
        from app.agents.verifier import CitationVerifierAgent
        from app.generation.llm_client import get_llm_client

        guard = PolicyGuardAgent()
        composer = AnswerComposerAgent(get_llm_client())
        verifier = CitationVerifierAgent()

        # ── Agent 1: Guard checks input (redundant but explicit for graph) ────
        try:
            await guard.check_input(request.query)
        except Exception:
            return self._make_refusal(
                answer_id=answer_id,
                reason="Query blocked by policy guard.",
                t0=t0,
            )

        # ── Step 1: Empty retrieval early exit ───────────────────────────────
        if not chunks:
            logger.info(
                "No chunks retrieved — returning refusal", query=request.query[:50]
            )
            return self._make_refusal(
                answer_id=answer_id,
                reason="INSUFFICIENT_CONTEXT: No relevant documents found for your query.",
                t0=t0,
            )

        # ── Agent 2: Answer Composer ──────────────────────────────────────────
        try:
            # We track token usage separately since Composer returns a dict
            llm = get_llm_client()
            from app.generation.prompt_builder import build_prompt

            messages = build_prompt(request.query, chunks, request.conversation_history)
            gen_result = await llm.generate(
                messages,
                temperature=0.1,
                use_pro=request.use_pro_model,
                model_provider=request.model_provider,
            )

            import json

            try:
                parsed_response = json.loads(gen_result.text)
            except json.JSONDecodeError:
                parsed_response = {
                    "answer": gen_result.text,
                    "citations": [],
                    "refusal_reason": "Failed to parse model output.",
                }
        except Exception as e:
            logger.error("Composer generation failed", error=str(e))
            return self._make_refusal(
                answer_id=answer_id,
                reason="Generation service temporarily unavailable. Please try again.",
                t0=t0,
            )

        answer_text = parsed_response.get("answer", "") or parsed_response.get(
            "refusal_reason", ""
        )

        # ── Agent 3: Citation Verifier ────────────────────────────────────────
        verification = verifier.verify(parsed_response, chunks)
        is_insufficient = verification["is_insufficient"]

        # ── Agent 4: Policy Guard (Output check) ──────────────────────────────
        from app.generation.safety import check_output_safety

        safety = check_output_safety(
            answer_text=answer_text,
            has_citations=verification["is_grounded"],
            is_factual_query=not is_insufficient,
        )

        if not safety.is_safe:
            logger.error(
                "Answer blocked by safety check",
                violations=safety.violations,
                answer_id=answer_id,
            )
            return self._make_refusal(
                answer_id=answer_id,
                reason="Response was blocked by safety filters. Please rephrase your question.",
                t0=t0,
            )

        final_text = safety.sanitized_text

        # Append sources section if we have verified citations
        if verification["citations"] and not is_insufficient:
            from app.generation.citations import format_sources_section

            final_text += format_sources_section(verification["citations"])

        citation_result = type(
            "CitationResult",
            (),
            {
                "is_grounded": verification["is_grounded"],
                "citations": verification["citations"],
            },
        )

        latency_ms = int((time.perf_counter() - t0) * 1000)

        # ── Step 6: Persist answer + audit log ────────────────────────────────
        await self._persist(
            answer_id=answer_id,
            request=request,
            gen_result=gen_result,
            citation_result=citation_result,
            final_text=final_text,
            latency_ms=latency_ms,
            db=db,
        )

        logger.info(
            "Generation pipeline complete",
            answer_id=answer_id,
            grounded=citation_result.is_grounded,
            citations=len(citation_result.citations),
            cost_usd=f"{gen_result.cost_usd:.6f}",
            latency_ms=latency_ms,
        )

        return GenerationResponse(
            answer_id=answer_id,
            answer_text=final_text,
            citations=citation_result.citations,
            is_grounded=citation_result.is_grounded,
            is_insufficient=is_insufficient,
            model_used=gen_result.model,
            provider=gen_result.provider,
            prompt_tokens=gen_result.prompt_tokens,
            completion_tokens=gen_result.completion_tokens,
            cost_usd=gen_result.cost_usd,
            latency_ms=latency_ms,
            safety_warnings=safety.warnings,
        )

    async def _persist(
        self,
        answer_id: str,
        request: GenerationRequest,
        gen_result: GenerationResult,
        citation_result: CitationResult,
        final_text: str,
        latency_ms: int,
        db: AsyncSession,
    ) -> None:
        """Write answer and audit log to database."""
        try:
            # Write answer
            answer = Answer(
                id=UUID(answer_id),
                user_id=UUID(request.user_id),
                tenant_id=UUID(request.tenant_id),
                query_text=request.query[:2000],
                answer_text=final_text,
                citations=[
                    {
                        "doc_id": c.doc_id,
                        "chunk_id": c.chunk_id,
                        "text_snippet": c.text_snippet[:200],
                        "section_title": c.section_title,
                        "page_number": c.page_number,
                        "verified": c.verified,
                    }
                    for c in citation_result.citations
                ],
                grounded=citation_result.is_grounded,
                model_used=gen_result.model,
                prompt_tokens=gen_result.prompt_tokens,
                completion_tokens=gen_result.completion_tokens,
            )
            db.add(answer)

            # Write audit log (sanitized)
            audit = AuditLog(
                user_id=UUID(request.user_id),
                tenant_id=UUID(request.tenant_id),
                action="query",
                query_text=scrub_pii(request.query[:200]),
                document_ids_accessed=list(
                    {c.document_id for c in request.retrieval_result.chunks}
                ),
                answer_id=UUID(answer_id),
                llm_model=gen_result.model,
                latency_ms=latency_ms,
                tokens_used=gen_result.prompt_tokens + gen_result.completion_tokens,
                cost_usd=gen_result.cost_usd,
            )
            db.add(audit)
            await db.commit()

        except Exception as e:
            logger.error("Failed to persist answer/audit log", error=str(e))
            # Non-fatal — we still return the answer to the user
            await db.rollback()

    def _make_refusal(
        self,
        answer_id: str,
        reason: str,
        t0: float,
    ) -> GenerationResponse:
        return GenerationResponse(
            answer_id=answer_id,
            answer_text=reason,
            citations=[],
            is_grounded=False,
            is_insufficient=True,
            model_used="none",
            provider="none",
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=0.0,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )


# Module-level singleton
_gen_pipeline: Optional[GenerationPipeline] = None


def get_generation_pipeline() -> GenerationPipeline:
    global _gen_pipeline
    if _gen_pipeline is None:
        _gen_pipeline = GenerationPipeline()
    return _gen_pipeline
