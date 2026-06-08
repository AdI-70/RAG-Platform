import asyncio
import json
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select

import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'backend'))

from app.core.config import settings
from app.db.models import FeedbackRecord, Answer

async def run_flywheel():
    """
    Continuous Optimization Flywheel (Phase 9.5)
    Extracts answers with negative feedback (rating <= 2), and appends their original 
    queries to the offline evaluation dataset as new adversarial/failure cases.
    """
    print("Starting Feedback Flywheel...")
    engine = create_async_engine(settings.database_url)
    async_session = async_sessionmaker(engine, expire_on_commit=False)

    EVAL_FILE = os.path.join(os.path.dirname(__file__), '..', 'backend', 'app', 'eval', 'datasets', 'eval_v1.jsonl')

    async with async_session() as session:
        # Fetch feedback records that indicate a failure (rating 1 or 2) or explicit hallucination
        stmt = select(FeedbackRecord).where(
            (FeedbackRecord.rating <= 2) | (FeedbackRecord.is_hallucination == True)
        )
        result = await session.execute(stmt)
        bad_feedback = result.scalars().all()
        
        if not bad_feedback:
            print("No negative feedback found. System is healthy.")
            return

        new_eval_cases = []
        for fb in bad_feedback:
            # Fetch original query
            answer = await session.get(Answer, fb.answer_id)
            if answer:
                # Prepare a new eval case. Since the user didn't like the answer,
                # we flag this case for manual review of the "expected" answer, 
                # but we immediately add it to the test suite to track regressions.
                eval_case = {
                    "id": f"flywheel_{fb.id}",
                    "query": answer.query_text,
                    "expected_answer_traits": [
                        "Avoid previous mistakes."
                    ]
                }
                if fb.comment:
                    eval_case["expected_answer_traits"].append(fb.comment)
                
                new_eval_cases.append(eval_case)

    # Append to eval dataset
    if new_eval_cases:
        with open(EVAL_FILE, "a") as f:
            for case in new_eval_cases:
                f.write(json.dumps(case) + "\n")
        print(f"Appended {len(new_eval_cases)} new test cases to {EVAL_FILE}")

        # In a real enterprise system, we would mark these FeedbackRecords as 'processed'
        # to avoid duplicating them in the next run. For simplicity, we just print here.

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(run_flywheel())
